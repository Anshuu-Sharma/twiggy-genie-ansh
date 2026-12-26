import { voiceNote } from "./voice.js";
import {
  $,
  button,
  dialog,
  diets,
  dishCard,
  element,
  icon,
  icons,
  notice,
  rupees,
} from "./ui.js";
import { catalog } from "./catalog.js";
import {
  canCancel,
  isActive,
  orderTicket,
  reviewTicket,
  updateReviews,
  updateTicket,
} from "./orders.js";
let token = sessionStorage.getItem("twiggy.token"),
  profile,
  cart,
  config,
  busy = false,
  tracking = false,
  activeQuote = null,
  lastOrders = [];
const group = new URLSearchParams(location.search).get("group");
const transcripts = () =>
  token ? "twiggy.thread." + token.slice(-12) : "twiggy.thread";
const browse = catalog({
  api,
  getCity: () => profile.city,
  getCuisines: () => config.cuisines,
  navigate,
  add: (dish) => send("Add " + dish.name, "menu_add", dish.id),
});
const compose = document.querySelector(".compose-wrap");
const mobileBag = $("mobile-bag");
function showBagShortcut() {
  mobileBag.hidden = !cart?.items.length || Boolean(group);
}
$("composer").onsubmit = (e) => {
  e.preventDefault();
  notice("Opening your kitchen…");
};
mobileBag.onclick = () => {
  $("bag-panel").focus({ preventScroll: true });
  $("bag-panel").scrollIntoView({ block: "start" });
};
function navigate(view) {
  const showChat = view === "chat";
  $("chat-space").hidden = !showChat;
  $("explore").hidden = showChat;
  for (const [id, selected] of [
    ["nav-chat", showChat],
    ["nav-explore", !showChat],
  ]) {
    if (selected) $(id).setAttribute("aria-current", "page");
    else $(id).removeAttribute("aria-current");
  }
  window.scrollTo({ top: 0, behavior: "instant" });
}
function conversation(open) {
  $("welcome").hidden = open;
  $("conversation").hidden = !open;
  (open ? $("chat-compose") : $("home-compose")).append(compose);
}
async function api(path, data, method) {
  const res = await fetch(path, {
    signal: AbortSignal.timeout(30000),
    method: method || (data === undefined ? "GET" : "POST"),
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: "Bearer " + token } : {}),
    },
    body: data === undefined ? undefined : JSON.stringify(data),
  });
  const value = await res.json();
  if (!res.ok)
    throw Object.assign(
      new Error(
        typeof value.detail === "string"
          ? value.detail
          : value.detail?.[0]?.msg || "Check the fields and try again.",
      ),
      { status: res.status },
    );
  return value;
}
$("close").onclick = () => $("modal").close();
function chips(labels) {
  const row = element("div", "", "constraint-chips");
  for (const label of labels) row.append(element("span", label));
  return row;
}
let currentRules = {};
function editMeal() {
  const form = element("form");
  const [priceLabel, price] = input("Meal budget in ₹", "number", currentRules.max_price ?? "");
  const [etaLabel, eta] = input("Delivery within minutes", "number", currentRules.max_eta ?? "");
  for (const field of [price, eta]) {
    field.min = "1";
    field.step = "1";
  }
  const [spiceLabel, spice] = input("Spice preference", "text", "Keep current", ["Keep current", "Mild", "Spicy"]);
  const [dishLabel, dish] = input("Dish or cuisine (optional)", "text");
  dish.maxLength = 90;
  form.append(element("p", "Blank fields keep current limits. Saved diet, budget and ingredient exclusions still apply.", "secondary"),
    dishLabel, priceLabel, etaLabel, spiceLabel, element("button", "Update suggestions", "primary full"));
  form.onsubmit = (event) => {
    event.preventDefault();
    if (busy) return notice("Wait for the current request to finish.");
    const request = ["Show me", spice.selectedIndex ? spice.value.toLowerCase() : "",
      dish.value.trim() || "dinner", price.value && "up to ₹" + price.value,
      eta.value && "within " + eta.value + " minutes"].filter(Boolean).join(" ");
    $("modal").close();
    send(request);
  };
  dialog("Edit meal request", form);
}
function matchNotes(r) {
  const f = r.preferences || {}, rules = r.meal_rules || {};
  const labels = [];
  const diet = rules.diet || r.profile?.diet;
  if (diet && diet !== "nonveg") labels.push(diets[diet] || diet);
  const avoid = [...new Set([...(r.profile?.allergens || []), ...(rules.allergens || [])])];
  if (avoid.length) labels.push("Avoid " + avoid.join(", ").replaceAll("_", " "));
  const limit = Math.min(rules.max_price ?? Infinity, r.profile?.budget ?? Infinity);
  if (Number.isFinite(limit)) labels.push("Up to " + rupees(limit));
  if (rules.max_eta) labels.push("Within " + rules.max_eta + " min");
  if (f.max_spice <= 3) labels.push("Spice ≤ " + f.max_spice + "/5");
  else if (f.min_spice >= 4) labels.push("Spice ≥ " + f.min_spice + "/5");
  return { labels, limit, avoid };
}
function displayMealRules(rules = {}) {
  currentRules = rules;
  const host = $("meal-rules");
  const labels = [];
  if (rules.diet) labels.push(diets[rules.diet] || rules.diet);
  if (rules.allergens?.length)
    labels.push(
      "Avoid " + rules.allergens.map((a) => a.replace("_", " ")).join(", "),
    );
  if (rules.max_price != null) labels.push("Up to " + rupees(rules.max_price));
  if (rules.max_eta != null) labels.push("Within " + rules.max_eta + " min");
  if (rules.unverified?.length)
    labels.push("Unverified ingredient: " + rules.unverified.join(", "));
  host.hidden = !labels.length;
  host.replaceChildren();
  if (!labels.length) return;
  host.className = "bag-content";
  host.append(
    element("strong", "For this meal"),
    chips(labels),
    button("Edit meal request", editMeal),
    button("Clear bag and meal preferences", () => {
      if (
        confirm(
          "Clear every dish and the preferences for this meal? Your account preferences will still apply.",
        )
      )
        return send("Clear cart", "clear");
    }),
  );
}
function displayCart(value) {
  cart = value;
  const count = value.items.reduce((sum, i) => sum + i.quantity, 0);
  $("bagCount").textContent = count;
  mobileBag.querySelector("span").textContent =
    "Bag (" + count + ") · " + rupees(value.total);
  showBagShortcut();
  updateReviews(activeQuote, cart);
  const bag = $("bag");
  bag.replaceChildren();
  if (!count) {
    const empty = element("div", "", "empty");
    const art = element("div", "", "bag-art");
    art.setAttribute("aria-hidden", "true");
    const paper = element("div", "", "paper-bag");
    paper.append(icon("sprout"));
    art.append(paper);
    empty.append(
      art,
      element("h3", "Your bag is empty"),
      element("p", "Choose a dish to see your total and delivery time."),
      button("Explore menus", () => browse.list(), "outline"),
    );
    bag.append(empty);
  } else {
    const body = element("div", "", "bag-content");
    body.append(element("strong", value.restaurant, "bag-restaurant"));
    for (const i of value.items) {
      const row = element("div", "", "bag-line"),
        label = element("div"),
        step = element("div", "", "stepper");
      label.append(
        element("strong", i.name),
        element("small", rupees(i.price * i.quantity)),
      );
      const minus = button("−", () =>
        send("Remove one " + i.name, "minus", i.id),
      );
      minus.setAttribute("aria-label", "Remove one " + i.name);
      const plus = button("+", () => send("Add one " + i.name, "plus", i.id));
      plus.setAttribute("aria-label", "Add one " + i.name);
      step.append(minus, element("span", i.quantity), plus);
      row.append(label, step);
      body.append(row);
    }
    const price = element("div", "", "bill-total");
    price.append(
      element("span", "Total"),
      element("strong", rupees(value.total)),
    );
    const eta = element("p", "", "eta");
    eta.append(
      icon("clock-3"),
      document.createTextNode(value.eta + " min estimated delivery"),
    );
    body.append(
      price,
      eta,
      button(
        "Review order",
        () => send("Review order", "preview"),
        "primary full",
      ),
    );
    bag.append(body);
  }
  icons();
}
function displayProfile() {
  $("address").querySelector("span").textContent = profile.city;
  $("address").setAttribute(
    "aria-label",
    profile.city + " · Delivery location and preferences",
  );
  $("service-moment").textContent = config.moment + " in " + profile.city;
  const labels = [diets[profile.diet]];
  if (profile.budget) labels.push(rupees(profile.budget) + " budget");
  if (profile.allergens.length)
    labels.push(
      "Avoid " +
        profile.allergens.map((a) => a.replaceAll("_", " ")).join(", "),
    );
  $("profile-summary").textContent = labels.join(" · ");
}
function rememberOrders(orders) {
  lastOrders = [...orders].sort((a, b) => b.created - a.created);
  const recent = lastOrders.find(
    (o) =>
      o.status !== "CANCELLED" &&
      o.city === profile.city &&
      o.cart.items.length,
  );
  $("usual").hidden = !recent;
  if (recent) {
    const dish = recent.cart.items[0];
    $("usual").querySelector("small").textContent =
      dish.name + " · " + recent.cart.restaurant;
    $("usual").onclick = () =>
      send("Add one " + dish.name + " again", "menu_add", dish.id);
  }
  for (const ticket of document.querySelectorAll("[data-order]")) {
    const order = orders.find((o) => o.order_id === ticket.dataset.order);
    if (order) updateTicket(ticket, order);
  }
}
function receipt(result, root) {
  if (result.preview)
    root.append(
      reviewTicket(
        result,
        (id) => send("yes", "chat", null, id),
        () => send("Review order", "preview"),
      ),
    );
  if (result.order) {
    root.append(orderTicket(result.order));
  }
}
function messageNode(message) {
  conversation(true);
  const n = element("div", message, "user-msg");
  if (message) $("thread").append(n);
  const wrap = element("article", "", "msg"),
    title = element("div", "Twiggy Genie", "sender"),
    tools = element("details", "", "tool-trace"),
    summary = element("summary", "Checking the kitchen…"),
    lines = element("div"),
    reply = element("p");
  title.prepend(icon("sparkles"));
  tools.append(summary, lines);
  wrap.append(title, tools, reply);
  $("thread").append(wrap);
  return { wrap, summary, lines, reply, tools };
}
function finalize(n, r) {
  n.reply.textContent = r.text;
  n.summary.textContent = r.calls + " tool call" + (r.calls === 1 ? "" : "s");
  n.tools.hidden = !r.calls;
  const { labels, limit, avoid } = matchNotes(r);
  if (labels.length && (r.offers?.length || r.preview)) {
    const row = chips(labels);
    row.append(button("Edit request", editMeal, "edit-request"));
    n.wrap.append(row);
  }
  if (r.offers?.length) {
    const list = element("div", "", "offers");
    for (const i of r.offers) {
      const card = dishCard(i, (x) => send("Add " + x.name, "add", x.id));
      const notes = [];
      const left = limit - i.price * i.quantity;
      if (Number.isFinite(left) && left >= 0 && !r.cart?.items.length)
        notes.push(left ? rupees(left) + " below your limit" : "Fits your exact budget");
      if (avoid.length && avoid.every(a => !i.allergens.includes(a)))
        notes.push("No excluded allergens listed");
      if (r.meal_rules?.max_eta >= i.eta)
        notes.push("Within your delivery window");
      if (notes.length)
        card.querySelector(".dish-bottom").before(element("p", notes.join(" · "), "match-note"));
      list.append(card);
    }
    n.wrap.append(list);
  }
  receipt(r, n.wrap);
  icons();
}
async function stream(path, opts, consume, delimiter = "\n") {
  const res = await fetch(path, {
    signal: AbortSignal.timeout(path === "/api/chat" ? 55000 : 120000),
    ...opts,
    headers: {
      Authorization: "Bearer " + token,
      "Content-Type": "application/json",
    },
  });
  if (!res.ok)
    throw Error("Connection failed (" + res.status + "). Please retry.");
  const reader = res.body.getReader(),
    decoder = new TextDecoder();
  let pending = "";
  while (true) {
    const { value, done } = await reader.read();
    pending += decoder.decode(value || new Uint8Array(), { stream: !done });
    const chunks = pending.split(delimiter);
    pending = chunks.pop();
    for (const line of chunks) {
      if (line.trim()) consume(line);
    }
    if (done) break;
  }
}
async function send(
  message,
  action = "chat",
  dish_id = null,
  confirmation_id = null,
) {
  if (busy || (!message && action === "chat")) return;
  busy = true;
  if ($("chat-space").hidden) navigate("chat");
  $("composer").querySelector(".send").disabled = true;
  $("message").value = "";
  const n = messageNode(message || action);
  const slow = setTimeout(() => {
    n.summary.textContent = "Still waiting for the kitchen…";
    notice("Still connected to this request. Please wait before trying again.");
  }, 5000);
  const trace = [];
  let completed = false;
  $("thread").setAttribute("aria-busy", "true");
  try {
    activeQuote = null;
    updateReviews(null, cart);
    await stream(
      "/api/chat",
      {
        method: "POST",
        body: JSON.stringify({
          message,
          action,
          dish_id,
          version: cart?.version,
          confirmation_id,
        }),
      },
      (line) => {
        const { event, data } = JSON.parse(line);
        if (event === "tool")
          n.summary.textContent = "Running " + data.name + "…";
        if (event === "trace") {
          const outcome = data.error
            ? "Couldn’t complete"
            : ["search_restaurants", "get_menu"].includes(data.name)
              ? data.count + " dishes"
              : data.status
                ? data.status.toLowerCase().replaceAll("_", " ")
                : data.total != null
                  ? rupees(data.total)
                  : "";
          const info = [
            data.name,
            outcome,
            data.ms != null ? data.ms + " ms" : "",
          ]
            .filter(Boolean)
            .join(" · ");
          trace.push(info);
          const line = element("div", info);
          line.prepend(icon(data.error ? "alert-circle" : "check"));
          n.lines.append(line);
        }
        if (event === "delta") n.reply.textContent += data;
        if (event === "failure") throw Error(data);
        if (event === "done") {
          completed = data.kind !== "error";
          if (data.profile) {
            profile = data.profile;
            displayProfile();
          }
          activeQuote = data.preview?.confirmation_id || null;
          displayCart(data.cart);
          displayMealRules(data.meal_rules);
          finalize(n, data);
          updateReviews(activeQuote, cart);
          if (data.order) {
            rememberOrders([
              data.order,
              ...lastOrders.filter((o) => o.order_id !== data.order.order_id),
            ]);
            if (isActive(data.order.status)) watchOrders();
          }
          const log = JSON.parse(sessionStorage.getItem(transcripts()) || "[]");
          log.push({ message: message || action, result: data, trace });
          sessionStorage.setItem(transcripts(), JSON.stringify(log.slice(-25)));
          if (
            localStorage.getItem("twiggy.speak") === "yes" &&
            window.speechSynthesis
          ) {
            const utter = new SpeechSynthesisUtterance(data.text);
            utter.lang = "en-IN";
            speechSynthesis.speak(utter);
          }
        }
      },
    );
    n.wrap.scrollIntoView({ block: "nearest" });
  } catch (e) {
    const approval = confirmation_id || /^(yes|yes please|yes confirm|confirm|haan|ha|haan ji)[.!? ]*$/i.test(message.trim());
    n.summary.textContent = "Request interrupted";
    n.reply.textContent = approval
      ? "Confirmation interrupted. Check Orders before trying again. No automatic retry was sent."
      : "Could not finish the request. Check your bag before trying again.";
    if (approval) n.wrap.append(button("Check orders", () => $("orders").click(), "outline"));
    try {
      await refresh();
    } catch {
      notice("Unable to refresh. Reconnect and check your orders.");
    }
  } finally {
    clearTimeout(slow);
    busy = false;
    $("thread").removeAttribute("aria-busy");
    $("composer").querySelector(".send").disabled = false;
  }
  return completed;
}
async function watchOrders() {
  if (tracking) return;
  tracking = true;
  try {
    await stream(
      "/api/events/orders",
      {},
      (line) => {
        if (line.trim().startsWith("data:"))
          rememberOrders(JSON.parse(line.trim().slice(5)));
      },
      "\n\n",
    );
  } catch {
    // Reconnect to the persisted order history after a transient disconnect.
  } finally {
    tracking = false;
    if (lastOrders.some((o) => isActive(o.status)))
      setTimeout(watchOrders, 2000);
  }
}
function input(label, type, value = "", choices) {
  const l = element("label", label),
    field = choices ? element("select") : element("input");
  field.setAttribute("aria-label", label);
  if (choices)
    choices.forEach((c) => field.append(new Option(diets[c] || c, c)));
  else field.type = type;
  field.value = value;
  l.append(field);
  return [l, field];
}
function settings() {
  const form = element("form"),
    fields = {};
  for (const [key, label, type, choices] of [
    ["name", "Your name", "text"],
    ["city", "Delivery city", "text", config.cities],
    ["address", "Delivery address", "text"],
    ["lat", "Latitude (optional)", "number"],
    ["lng", "Longitude (optional)", "number"],
    ["diet", "Diet", "text", ["nonveg", "veg", "jain", "eggetarian"]],
    ["budget", "Default budget in ₹ (optional)", "number"],
  ]) {
    const [l, f] = input(label, type, profile[key] ?? "", choices);
    if (type === "number") f.step = "any";
    form.append(l);
    fields[key] = f;
  }
  const allergens = element("fieldset", "", "allergen-fields");
  allergens.append(element("legend", "Avoid allergens"));
  const check = {};
  config.allergens.forEach((a) => {
    const l = element("label", a.replace("_", " "), "check"),
      i = element("input");
    i.type = "checkbox";
    i.checked = profile.allergens.includes(a);
    l.prepend(i);
    allergens.append(l);
    check[a] = i;
  });
  const submit = element("button", "Save preferences", "primary full");
  form.append(allergens, submit);
  form.onsubmit = async (e) => {
    e.preventDefault();
    try {
      let data = Object.fromEntries(
        Object.entries(fields).map(([k, f]) => [
          k,
          ["lat", "lng", "budget"].includes(k)
            ? f.value === ""
              ? null
              : Number(f.value)
            : f.value,
        ]),
      );
      data.allergens = Object.keys(check).filter((k) => check[k].checked);
      await api("/api/me", data, "PUT");
      $("modal").close();
      await refresh();
      notice("Preferences saved");
    } catch (e) {
      notice(e.message);
    }
  };
  dialog("Your preferences", form);
}
function authForm(mode) {
  const form = element("form"),
    [le, email] = input("Email", "email"),
    [lp, password] = input("Password · 8 or more characters", "password");
  email.required = password.required = true;
  password.minLength = 8;
  const submit = element(
    "button",
    mode === "login" ? "Sign in" : "Create account",
    "primary full",
  );
  form.append(le, lp, submit);
  form.onsubmit = async (e) => {
    e.preventDefault();
    try {
      const r = await api("/api/auth/" + mode, {
        email: email.value,
        password: password.value,
        profile,
      });
      setToken(r.token);
      location.reload();
    } catch (err) {
      notice(err.message);
    }
  };
  dialog(submit.textContent, form);
}
function audioUpload() {
  voiceNote({
    dialog,
    element,
    button,
    token,
    notice,
    onText: (text) => {
      $("message").value = text;
      $("message").focus();
    },
  });
}
function account() {
  const list = element("div", "", "list");
  list.append(
    button("Delivery and dietary preferences", settings),
    button("Transcribe a voice recording", audioUpload),
    button("Sign in to an existing account", () => authForm("login")),
    button("Create a named account", () => authForm("signup")),
    button("Copy MCP URL", () => copy(location.origin + "/mcp")),
    button("Copy my MCP bearer token", () => copy(token)),
    button(
      "Read replies aloud · " +
        (localStorage.getItem("twiggy.speak") === "yes" ? "on" : "off"),
      () => {
        localStorage.setItem(
          "twiggy.speak",
          localStorage.getItem("twiggy.speak") === "yes" ? "no" : "yes",
        );
        account();
      },
    ),
    button("Sign out", async () => {
      await api("/api/auth/logout", {});
      sessionStorage.removeItem(transcripts());
      sessionStorage.removeItem("twiggy.token");
      location.reload();
    }),
  );
  dialog(
    "Your account",
    element("p", profile.name + " · " + profile.city),
    list,
  );
}
function setToken(t) {
  token = t;
  sessionStorage.setItem("twiggy.token", t);
}
async function copy(text) {
  try {
    await navigator.clipboard.writeText(text);
    notice("Copied");
  } catch {
    const box = element("textarea");
    box.value = text;
    dialog("Copy", box);
    box.select();
  }
}
async function orderList() {
  const rows = await api("/api/orders");
  rememberOrders(rows);
  const list = element("div", "", "list");
  if (!rows.length) {
    const empty = element("div", "", "result-empty");
    empty.append(
      icon("receipt-text"),
      element("strong", "No orders yet"),
      element("p", "Confirmed orders and delivery updates will appear here."),
    );
    list.append(empty);
  }
  for (const o of rows) {
    const n = orderTicket(o),
      actions = element("div", "", "order-actions");
    actions.append(
      button("Track in chat", () => {
        $("modal").close();
        return send("Track my order", "track", o.order_id);
      }),
    );
    const cancel = button(
      "Cancel order",
      () => {
        if (confirm("Cancel this order?")) {
          $("modal").close();
          return send("Cancel order", "cancel", o.order_id);
        }
      },
      "text-button",
    );
    cancel.dataset.cancel = "true";
    cancel.hidden = !canCancel(o.status);
    actions.append(cancel);
    n.append(actions);
    list.append(n);
  }
  dialog("Your orders", list);
  if (rows.some((o) => isActive(o.status))) watchOrders();
}
async function refresh() {
  const me = await api("/api/me");
  const previousCity = profile?.city;
  profile = me.profile;
  displayProfile();
  if (previousCity !== profile.city) browse.reset();
  activeQuote = me.pending?.confirmation_id || null;
  displayCart(me.cart);
  displayMealRules(me.meal_rules);
  rememberOrders(me.orders);
  if (!$("explore").hidden) await browse.list();
  else if (!$("welcome").hidden) browse.nearby();
  return me;
}
async function shared() {
  const root = $("group-space");
  root.hidden = false;
  $("chat-space").hidden = true;
  $("personal-panel").hidden = true;
  document.querySelector(".view-nav").hidden = true;
  document.querySelector(".header-actions").hidden = true;
  const path = "/api/group/" + encodeURIComponent(group);
  try {
    const data = await api(path);
    const head = element("div", "", "browse-head");
    head.append(
      element("span", "Shared bag", "section-mark"),
      element("h1", "Group menu"),
      element(
        "p",
        "Add a dish to the host’s bag. The host reviews and places the order.",
      ),
    );
    const dishes = element("div", "", "menu-dishes");
    root.replaceChildren(head, dishes);
    for (const item of data.options) {
      dishes.append(
        dishCard(item, async () => {
          try {
            await api(path, {
              dish_id: item.id,
              quantity: 1,
              expected_version: data.cart.version,
            });
            await shared();
            notice("Added to the group bag");
          } catch (e) {
            await shared();
            notice(e.message);
          }
        }),
      );
    }
    $("bagCount").textContent = data.cart.items.reduce(
      (s, i) => s + i.quantity,
      0,
    );
    const bag = element("div", "", "bag-content");
    if (!data.cart.items.length)
      bag.append(element("p", "No dishes yet.", "secondary"));
    for (const i of data.cart.items) {
      const line = element("div", "", "bill-line");
      line.append(
        element("span", i.quantity + " × " + i.name),
        element("strong", rupees(i.price * i.quantity)),
      );
      bag.append(line);
    }
    const total = element("div", "", "bill-total");
    total.append(
      element("span", "Total"),
      element("strong", rupees(data.cart.total)),
    );
    bag.append(total);
    $("bag").replaceChildren(bag);
    icons();
  } catch (e) {
    root.replaceChildren(
      element(
        "h1",
        e.status === 404
          ? "This group link has expired"
          : "Group menu unavailable",
      ),
      element("p", e.message),
      button("Open Twiggy Genie", () => location.assign("/"), "primary"),
    );
    $("bag-panel").hidden = true;
  }
}
async function boot() {
  icons();
  if (group) {
    await shared();
    return;
  }
  config = await api("/api/config");
  // Demo links create fresh profiles, never shared credentials or carts.
  const url = new URL(location.href);
  const demo = new Map([
    ["veg", { city: "Bengaluru", diet: "veg" }],
    ["egg", { city: "Mumbai", diet: "eggetarian" }],
  ]).get(url.searchParams.get("demo"));
  if (!token) setToken((await api("/api/eval/token", demo || {})).token);
  if (demo) {
    url.searchParams.delete("demo");
    history.replaceState(null, "", url);
  }
  let me;
  try {
    me = await refresh();
  } catch (error) {
    if (error.status !== 401) throw error;
    setToken((await api("/api/eval/token", {})).token);
    me = await refresh();
  }
  const logs = JSON.parse(sessionStorage.getItem(transcripts()) || "[]");
  for (const { message, result, trace } of logs) {
    const n = messageNode(message);
    trace.forEach((t) => n.lines.append(element("div", t)));
    finalize(n, result);
  }
  if (
    !logs.length &&
    me.pending &&
    me.pending.version === cart.version &&
    me.pending.expires_at > Date.now() / 1000
  ) {
    const n = messageNode("");
    finalize(n, {
      kind: me.pending.twice ? "high_value" : "preview",
      text: me.pending.twice
        ? "Confirm this high-value order a second time."
        : "Your last review",
      preview: me.pending,
      calls: 0,
    });
  }
  updateReviews(activeQuote, cart);
  rememberOrders(me.orders);
  if (me.orders.some((o) => isActive(o.status))) watchOrders();
  const special = $("moment-picks");
  special.textContent = config.moment + " picks";
  special.append(icon("arrow-right"));
  special.hidden = false;
  special.onclick = () => send("Suggest " + config.moment);
  $("nav-chat").onclick = () => {
    navigate("chat");
    if (!$("welcome").hidden) browse.nearby();
  };
  $("nav-explore").onclick = $("see-menus").onclick = () => browse.list();
  icons();
  document
    .querySelectorAll("[data-prompt]")
    .forEach((b) => (b.onclick = () => send(b.dataset.prompt)));
  $("reset").onclick = async () => {
    if (busy) return;
    if (!(await send("", "reset"))) return;
    sessionStorage.removeItem(transcripts());
    $("thread").replaceChildren();
    conversation(false);
    await browse.nearby();
    $("message").focus({ preventScroll: true });
  };
  $("composer").onsubmit = (e) => {
    e.preventDefault();
    send($("message").value.trim());
  };
  $("message").onkeydown = (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      $("composer").requestSubmit();
    }
  };
  $("voice").onclick = () => {
    const Voice = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!Voice) {
      audioUpload();
      return;
    }
    const rec = new Voice();
    rec.lang = "en-IN";
    rec.onresult = (e) => {
      $("message").value = e.results[0][0].transcript;
      $("message").focus();
    };
    rec.onerror = (e) => {
      notice("Browser dictation: " + e.error);
      if (["network", "service-not-allowed", "audio-capture"].includes(e.error))
        audioUpload();
    };
    rec.start();
    notice("Listening…");
  };
  $("share").onclick = async () => {
    try {
      const { path } = await api("/api/group", {});
      const url = location.origin + path;
      dialog(
        "Invite to your bag",
        element(
          "p",
          "Anyone with this link can add dishes. Checkout closes the link.",
        ),
        element("small", url),
        button("Copy group link", () => copy(url), "primary full"),
      );
    } catch (e) {
      notice(e.message);
    }
  };
  $("prefs").onclick = $("address").onclick = settings;
  $("account").onclick = account;
  $("orders").onclick = () => orderList().catch((e) => notice(e.message));
  let syncing = false;
  const sync = async () => {
    if (!busy && !syncing && !document.hidden) {
      syncing = true;
      const currentToken = token;
      try {
        const current = await api("/api/me");
        if (busy || currentToken !== token) return;
        profile = current.profile;
        displayProfile();
        activeQuote = current.pending?.confirmation_id || null;
        displayCart(current.cart);
        displayMealRules(current.meal_rules);
        rememberOrders(current.orders);
        if (current.orders.some((o) => isActive(o.status))) watchOrders();
      } catch {} finally { syncing = false; }
    }
  };
  window.addEventListener("focus", sync);
  setInterval(sync, 12000);
  setInterval(() => {
    if (activeQuote && !document.hidden) updateReviews(activeQuote, cart);
  }, 1000);
}
boot()
  .catch((e) => {
    const root = $("chat-space");
    root.replaceChildren(
      element("h1", "Couldn't open your kitchen"),
      element("p", e.message),
      button("Try again", () => location.reload(), "primary"),
    );
    $("bag-panel").hidden = true;
  })
  .finally(() => {
    document.querySelector(".mast").inert = false;
    $("workspace").inert = false;
    $("workspace").removeAttribute("aria-busy");
  });
