export const $ = (id) => document.getElementById(id);
export const element = (tag, text = "", cls = "") =>
  Object.assign(document.createElement(tag), {
    textContent: text,
    className: cls,
  });
export const rupees = (n) => "₹" + Number(n).toLocaleString("en-IN");
export const diets = {
  nonveg: "All diets",
  veg: "Vegetarian",
  jain: "Jain",
  eggetarian: "Eggetarian",
};
export const dishDiets = { nonveg: "Non-veg", veg: "Veg", egg: "Contains egg" };
export const icon = (name) => {
  const node = element("i");
  node.dataset.lucide = name;
  node.setAttribute("aria-hidden", "true");
  return node;
};
export const icons = () =>
  window.lucide?.createIcons({ attrs: { "aria-hidden": "true" } });
export function button(caption, action, cls = "secondary-action") {
  const b = element("button", caption, cls);
  b.type = "button";
  b.onclick = () =>
    Promise.resolve()
      .then(action)
      .catch((e) => notice(e.message));
  return b;
}
export function notice(text) {
  const target = $("modal").open ? $("dialog-notice") : $("snack");
  target.textContent = text;
  clearTimeout(target.timer);
  target.timer = setTimeout(() => (target.textContent = ""), 5000);
}
export function dialog(title, ...nodes) {
  $("dialogTitle").textContent = title;
  $("dialogContent").replaceChildren(...nodes);
  $("dialog-notice").textContent = "";
  if (!$("modal").open) $("modal").showModal();
  icons();
}
export function dishCard(item, add) {
  const card = element("article", "", "card dish-card");
  const intro = element("div", "", "dish-intro");
  const kind = element(
    "span",
    dishDiets[item.veg_type] || item.veg_type,
    "diet-marker",
  );
  kind.dataset.diet = item.veg_type;
  intro.append(kind);
  if (item.jain_friendly && item.veg_type === "veg")
    intro.append(element("span", "Jain-friendly", "diet-note"));
  if (item.rating)
    intro.append(element("span", "★ " + item.rating.toFixed(1), "dish-rating"));
  const title = element("h3", item.name);
  const meta = element("div", "", "dish-meta");
  if (item.restaurant) meta.append(element("span", item.restaurant));
  meta.append(
    element("span", item.eta + " min"),
    element("span", "Spice " + item.spice_level + "/5"),
  );
  const details = element("details", "", "declarations");
  details.append(
    element("summary", "Diet and allergens"),
    element(
      "p",
      "Declared allergens: " +
        (item.allergens.map((a) => a.replaceAll("_", " ")).join(", ") ||
          "none listed") +
        ". The catalog does not report cross-contact.",
    ),
  );
  const quantity = item.quantity || 1;
  const bottom = element("div", "", "dish-bottom");
  const cost = element("strong", rupees(item.price * quantity));
  if (quantity > 1)
    cost.append(element("small", quantity + " × " + rupees(item.price)));
  const choose = button(
    quantity > 1 ? "Add " + quantity : "Add",
    () => add(item),
    "add-dish",
  );
  choose.setAttribute("aria-label", choose.textContent + " " + item.name);
  choose.prepend(icon("plus"));
  bottom.append(cost, choose);
  card.append(intro, title, meta, details, bottom);
  return card;
}
