import { voiceNote } from "./voice.js";
const $ = (id) => document.getElementById(id);
const element = (tag, text = "", cls = "") =>
  Object.assign(document.createElement(tag), {
    textContent: text,
    className: cls,
  });
const button = (caption, action, cls = "secondary-action") => {
  const b = element("button", caption, cls);
  b.type = "button";
  b.onclick = () => Promise.resolve(action()).catch((e) => notice(e.message));
  return b;
};
const icons = () => window.lucide?.createIcons();
const rupees = (n) => "₹" + Number(n).toLocaleString("en-IN");
let token = sessionStorage.getItem("twiggy.token"),
  profile,
  cart,
  config,
  busy = false,
  liveOrder,
  controller;
const group = new URLSearchParams(location.search).get("group");
const transcripts = () =>
  token ? "twiggy.thread." + token.slice(-12) : "twiggy.thread";
function notice(message) {
  $("snack").textContent = message;
  clearTimeout(notice.timer);
  notice.timer = setTimeout(() => ($("snack").textContent = ""), 4000);
}
async function api(path, data, method) {
  const res = await fetch(path, {
    method: method || (data === undefined ? "GET" : "POST"),
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: "Bearer " + token } : {}),
    },
    body: data === undefined ? undefined : JSON.stringify(data),
  });
  const value = await res.json();
  if (!res.ok)
    throw Error(
      typeof value.detail === "string"
        ? value.detail
        : "Check the fields and try again.",
    );
  return value;
}
function dialog(title, ...nodes) {
  $("dialogTitle").textContent = title;
  $("dialogContent").replaceChildren(...nodes);
  if (!$("modal").open) $("modal").showModal();
}
$("close").onclick = () => $("modal").close();
function displayMealRules(rules = {}) {
  const host = $("meal-rules");
  const labels = [];
  if (rules.diet) labels.push(rules.diet);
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
    element("p", labels.join(" · "), "secondary"),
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
  $("bagCount").textContent = value.items.reduce((s, i) => s + i.quantity, 0);
  const bag = $("bag");
  bag.replaceChildren();
  if (!value.items.length) {
    const empty = element("div", "", "empty");
    empty.innerHTML =
      '<div class="empty-icon"><i data-lucide="shopping-bag"></i></div><h3>Your bag is empty</h3><p>Pick a dish with Genie and your meal will appear here.</p>';
    bag.append(empty);
    icons();
    return;
  }
  const body = element("div", "", "bag-content");
  body.append(element("small", value.restaurant));
  for (const i of value.items) {
    const r = element("div", "", "line"),
      step = element("div", "", "stepper");
    step.append(
      button("−", () => send("", "minus", i.id)),
      element("span", i.quantity),
      button("+", () => send("", "plus", i.id)),
    );
    r.append(element("strong", i.name), step);
    body.append(r, element("small", rupees(i.price * i.quantity)));
  }
  const total = element("div", "", "price");
  total.append(
    element("strong", "Total"),
    element("strong", rupees(value.total)),
  );
  body.append(
    total,
    element("small", "Estimated " + value.eta + " min · No extra fees"),
    button(
      "Review order",
      () => send("Review order", "preview"),
      "primary full",
    ),
  );
  bag.append(body);
}
function card(i, add) {
  const n = element("div", "", "card");
  const row = element("div", "", "row");
  const title = element("div");
  title.append(
    element("strong", i.name),
    element(
      "small",
      (i.restaurant ? i.restaurant + " · " : "") +
        rupees(i.price) +
        " · " +
        i.eta +
        " min",
    ),
  );
  row.append(
    title,
    button("Add", () => add(i)),
  );
  const details = element("details");
  details.append(
    element("summary", "Diet and allergens"),
    element(
      "span",
      i.veg_type +
        " · Spice " +
        i.spice_level +
        "/5 · Declared allergens: " +
        (i.allergens.join(", ") || "none listed") +
        ". Catalog declarations exclude cross-contact information.",
    ),
  );
  n.append(row, details);
  return n;
}
function receipt(result, root) {
  const q = result.preview,
    o = result.order;
  if (q) {
    const n = element("div", "", "receipt");
    n.append(
      element("strong", q.restaurant),
      ...q.items.map((i) =>
        element(
          "div",
          i.quantity + " × " + i.name + " · " + rupees(i.price * i.quantity),
        ),
      ),
      element("div", q.address + ", " + q.city + " · " + q.eta + " min"),
      element("strong", "Total " + rupees(q.total)),
      document.createElement("br"),
    );
    n.append(
      button(
        result.kind === "high_value"
          ? "Yes, confirm " + rupees(q.total)
          : "Yes, place order",
        () => send("yes", "chat", null, q.confirmation_id),
        "primary",
      ),
    );
    root.append(n);
  }
  if (o) {
    const n = element("div", "", "receipt");
    n.append(
      element("strong", o.order_id),
      element("p", o.status.replaceAll("_", " "), "status"),
      element("small", o.cart.restaurant + " · " + rupees(o.cart.total)),
    );
    n.dataset.order = o.order_id;
    root.append(n);
    if (!["DELIVERED", "CANCELLED"].includes(o.status) && !liveOrder)
      watchOrders();
  }
}
function messageNode(message) {
  $("welcome").hidden = true;
  const n = element("div", message, "user-msg");
  if (message) $("thread").append(n);
  const wrap = element("article", "", "msg"),
    title = element("div", "✳  Twiggy Genie", "sender"),
    tools = element("details"),
    summary = element("summary", "Checking the kitchen…"),
    lines = element("div"),
    reply = element("p");
  tools.append(summary, lines);
  wrap.append(title, tools, reply);
  $("thread").append(wrap);
  return { wrap, summary, lines, reply, tools };
}
function finalize(n, r) {
  n.reply.textContent = r.text;
  n.summary.textContent = r.calls + " tool call" + (r.calls === 1 ? "" : "s");
  n.tools.hidden = !r.calls;
  if (r.offers?.length) {
    const list = element("div", "", "offers");
    r.offers.forEach((i) =>
      list.append(card(i, (x) => send("Add " + x.name, "add", x.id))),
    );
    n.wrap.append(list);
  }
  receipt(r, n.wrap);
}
async function stream(path, opts, consume, delimiter = "\n") {
  const res = await fetch(path, {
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
  $("composer").querySelector(".send").disabled = true;
  $("message").value = "";
  const n = messageNode(message || action);
  let trace = [];
  try {
    document
      .querySelectorAll(".receipt button")
      .forEach((b) => (b.disabled = true));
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
          const info =
            data.name + (data.error ? " · failed" : " · " + data.ms + " ms");
          trace.push(info);
          n.lines.append(element("div", info));
        }
        if (event === "delta") n.reply.textContent += data;
        if (event === "failure") throw Error(data);
        if (event === "done") {
          if (data.profile) profile = data.profile;
          displayCart(data.cart);
          displayMealRules(data.meal_rules);
          finalize(n, data);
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
    n.reply.textContent = e.message;
    try {
      displayCart(await api("/api/cart"));
    } catch {}
  } finally {
    busy = false;
    $("composer").querySelector(".send").disabled = false;
  }
}
async function watchOrders() {
  if (liveOrder) return;
  liveOrder = true;
  controller = new AbortController();
  try {
    await stream(
      "/api/events/orders",
      { signal: controller.signal },
      (line) => {
        const orders = JSON.parse(line.trim().slice(5));
        for (const node of document.querySelectorAll("[data-order]")) {
          const order = orders.find((o) => o.order_id === node.dataset.order);
          if (order)
            node.querySelector(".status").textContent = order.status.replaceAll(
              "_",
              " ",
            );
        }
        liveOrder = orders.some(
          (o) => !["DELIVERED", "CANCELLED"].includes(o.status),
        );
      },
      "\n\n",
    );
  } catch {
    liveOrder = false;
  }
  if (liveOrder) {
    liveOrder = false;
    setTimeout(watchOrders, 1000);
  }
}
function input(label, type, value = "", choices) {
  const l = element("label", label),
    field = choices ? element("select") : element("input");
  if (choices) choices.forEach((c) => field.append(new Option(c, c)));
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
  form.append(element("strong", "Avoid allergens"));
  const check = {};
  config.allergens.forEach((a) => {
    const l = element("label", a.replace("_", " "), "check"),
      i = element("input");
    i.type = "checkbox";
    i.checked = profile.allergens.includes(a);
    l.prepend(i);
    form.append(l);
    check[a] = i;
  });
  const submit = element("button", "Save preferences", "primary full");
  form.append(submit);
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
  const rows = await api("/api/orders"),
    list = element("div", "", "list");
  if (!rows.length)
    list.append(element("p", "Your confirmed orders will appear here."));
  for (const o of rows) {
    const n = element("section", "", "card");
    n.append(
      element("strong", o.cart.restaurant),
      element(
        "p",
        o.status.replaceAll("_", " ") + " · " + rupees(o.cart.total),
      ),
      element("small", o.order_id),
    );
    n.append(
      button("Track", () => {
        $("modal").close();
        return send("Track my order", "track", o.order_id);
      }),
    );
    if (["PLACED", "ACCEPTED"].includes(o.status))
      n.append(
        button("Cancel order", () => {
          if (confirm("Cancel this order?")) {
            $("modal").close();
            return send("Cancel order", "cancel", o.order_id);
          }
        }),
      );
    list.append(n);
  }
  dialog("Your orders", list);
}
async function refresh() {
  const me = await api("/api/me");
  profile = me.profile;
  displayCart(me.cart);
  displayMealRules(me.meal_rules);
  $("address").querySelector("span").textContent = profile.city;
  return me;
}
async function shared() {
  const data = await api("/api/group/" + encodeURIComponent(group));
  $("welcome").hidden = true;
  $("composer").closest(".compose-wrap").hidden = true;
  const root = $("thread");
  root.replaceChildren(
    element("h1", "Group menu"),
    element(
      "p",
      "Add a dish to the host’s bag. The host reviews and places the order.",
    ),
  );
  data.options.forEach((i) =>
    root.append(
      card(i, async () => {
        await api("/api/group/" + encodeURIComponent(group), {
          dish_id: i.id,
          quantity: 1,
          expected_version: data.cart.version,
        });
        await shared();
        notice("Added to group bag");
      }),
    ),
  );
  $("bagCount").textContent = data.cart.items.reduce(
    (s, i) => s + i.quantity,
    0,
  );
  $("bag").replaceChildren(
    element(
      "p",
      data.cart.items.map((i) => i.quantity + " × " + i.name).join(", ") ||
        "No dishes yet",
      "bag-content",
    ),
    element("strong", rupees(data.cart.total), "bag-content"),
  );
  for (const id of ["reset", "account", "address", "orders", "share"])
    $(id).hidden = true;
}
async function boot() {
  icons();
  if (group) {
    await shared();
    return;
  }
  config = await api("/api/config");
  if (!token) setToken((await api("/api/eval/token", {})).token);
  let me;
  try {
    me = await refresh();
  } catch {
    setToken((await api("/api/eval/token", {})).token);
    me = await refresh();
  }
  const logs = JSON.parse(sessionStorage.getItem(transcripts()) || "[]");
  for (const { message, result, trace } of logs) {
    const n = messageNode(message);
    trace.forEach((t) => n.lines.append(element("div", t)));
    finalize(n, result);
  }
  const oldReviews = [...document.querySelectorAll(".receipt button")];
  oldReviews.forEach(
    (b, i) =>
      (b.disabled = !(
        i === oldReviews.length - 1 &&
        me.pending &&
        logs.at(-1)?.result.preview?.confirmation_id ===
          me.pending.confirmation_id
      )),
  );
  if (!logs.length && me.pending) {
    const n = messageNode("");
    finalize(n, { text: "Your last review", preview: me.pending, calls: 0 });
  }
  const special = button(
    config.moment + " picks",
    () => send("Suggest " + config.moment),
    "pill",
  );
  document.querySelector(".section-title small").replaceWith(special);
  document
    .querySelectorAll("[data-prompt]")
    .forEach((b) => (b.onclick = () => send(b.dataset.prompt)));
  $("reset").onclick = async () => {
    if (busy) return;
    await send("", "reset");
    sessionStorage.removeItem(transcripts());
    $("thread").replaceChildren();
    $("welcome").hidden = false;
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
  const sync = async () => {
    if (!busy && !document.hidden) {
      try {
        displayCart(await api("/api/cart"));
      } catch {}
    }
  };
  window.addEventListener("focus", sync);
  setInterval(sync, 12000);
}
boot().catch((e) => notice(e.message));
