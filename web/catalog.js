import { $, button, dishCard, element, icon, icons, rupees } from "./ui.js";

const cuisineIcons = {
  Biryani: "cooking-pot",
  Chinese: "soup",
  Desserts: "ice-cream-cone",
  Healthy: "leaf",
  "North Indian": "flame",
  Seafood: "fish",
  "South Indian": "utensils",
  "Street Food": "sandwich",
};
function kitchenRow(place, open) {
  const row = button("", () => open(place), "kitchen-row");
  const tile = element("span", "", "kitchen-mark");
  tile.dataset.cuisine = place.cuisine;
  tile.append(icon(cuisineIcons[place.cuisine] || "store"));
  const info = element("span", "", "kitchen-info");
  info.append(
    element("strong", place.name),
    element("small", place.cuisine + " · From " + rupees(place.min_price)),
  );
  const stats = element("span", "", "kitchen-stats");
  stats.append(
    element("b", "★ " + place.rating.toFixed(1)),
    element("small", "From " + place.eta + " min"),
  );
  row.append(tile, info, stats, icon("chevron-right"));
  return row;
}
function empty(title, detail, action, retry) {
  const box = element("div", "", "result-empty");
  box.append(
    icon("utensils"),
    element("strong", title),
    element("p", detail),
    button(action, retry),
  );
  return box;
}
function select(name, label, values, current) {
  const wrapper = element("label", label);
  const field = element("select");
  field.name = name;
  field.setAttribute("aria-label", label);
  for (const [value, caption] of values) field.add(new Option(caption, value));
  field.value = current || "";
  wrapper.append(field);
  return wrapper;
}

export function catalog({ api, getCity, getCuisines, navigate, add }) {
  let filters = new URLSearchParams(),
    generation = 0,
    homeGeneration = 0;
  const panel = $("explore");
  const addOne = (dish) => add(dish);
  function reset() {
    filters = new URLSearchParams();
    generation++;
    homeGeneration++;
  }
  const queryPath = (path) =>
    path + (filters.size ? "?" + filters.toString() : "");

  async function nearby() {
    const current = ++homeGeneration,
      host = $("nearby-list");
    host.textContent = "Finding open restaurants…";
    try {
      const data = await api("/api/restaurants");
      if (current !== homeGeneration) return;
      host.replaceChildren(
        ...data.restaurants.slice(0, 3).map((r) =>
          kitchenRow(r, (p) => {
            filters = new URLSearchParams();
            return menu(p);
          }),
        ),
      );
      if (!data.restaurants.length)
        host.textContent = "No open kitchens match your current preferences.";
    } catch (error) {
      if (current === homeGeneration)
        host.replaceChildren(
          empty("Kitchens unavailable", error.message, "Try again", nearby),
        );
    }
    icons();
  }

  async function list(focus = false) {
    const current = ++generation;
    navigate("explore");
    const head = element("div", "", "browse-head");
    head.append(
      element("span", getCity(), "section-mark"),
      element("h1", "Explore menus"),
    );
    const form = element("form", "", "filters");
    const search = element("input");
    search.type = "search";
    search.name = "query";
    search.maxLength = 150;
    search.setAttribute("aria-label", "Find a dish or restaurant");
    search.placeholder = "Search dishes or restaurants";
    search.value = filters.get("query") || "";
    const bar = element("label", "", "search-box");
    bar.append(icon("search"), search);
    const options = element("div", "", "filter-fields");
    options.append(
      select(
        "cuisine",
        "Cuisine",
        [["", "All cuisines"], ...getCuisines().map((c) => [c, c])],
        filters.get("cuisine"),
      ),
      select(
        "max_price",
        "Dish price",
        [
          ["", "Any price"],
          ["199", "Under ₹200"],
          ["299", "Under ₹300"],
          ["499", "Under ₹500"],
        ],
        filters.get("max_price"),
      ),
      select(
        "min_rating",
        "Kitchen rating",
        [
          ["", "Any rating"],
          ["4", "4.0 or higher"],
          ["4.5", "4.5 or higher"],
        ],
        filters.get("min_rating"),
      ),
      select(
        "max_eta",
        "Delivery",
        [
          ["", "Any time"],
          ["20", "Within 20 min"],
          ["30", "Within 30 min"],
          ["45", "Within 45 min"],
        ],
        filters.get("max_eta"),
      ),
    );
    const actions = element("div", "", "filter-actions");
    const veg = element("label", "", "check");
    const check = element("input");
    check.type = "checkbox";
    check.name = "veg";
    check.value = "true";
    check.checked = filters.has("veg");
    veg.append(check, document.createTextNode("Vegetarian only"));
    const clear = () => {
      filters = new URLSearchParams();
      return list(true);
    };
    const apply = element("button", "Show results", "primary");
    actions.append(veg, button("Reset filters", clear, "text-button"), apply);
    form.append(bar, options, actions);
    const count = element("h2", "Finding kitchens…", "results-count");
    count.setAttribute("role", "status");
    const rows = element("div", "", "kitchens");
    panel.replaceChildren(head, form, count, rows);
    form.onsubmit = (e) => {
      e.preventDefault();
      filters = new URLSearchParams();
      for (const [key, value] of new FormData(form)) {
        if (value.trim()) filters.set(key, value.trim());
      }
      list(true);
    };
    if (focus) {
      count.tabIndex = -1;
      count.focus({ preventScroll: true });
    }
    icons();
    try {
      const data = await api(queryPath("/api/restaurants"));
      if (current !== generation) return;
      count.textContent =
        data.restaurants.length +
        (data.restaurants.length === 1 ? " open kitchen" : " open kitchens");
      rows.replaceChildren(...data.restaurants.map((r) => kitchenRow(r, menu)));
      if (!data.restaurants.length)
        rows.append(
          empty(
            "No matching kitchens",
            "Try another dish or adjust your filters.",
            "Clear filters",
            clear,
          ),
        );
    } catch (error) {
      if (current !== generation) return;
      count.textContent = "Couldn't load kitchens";
      rows.append(
        empty("Menus unavailable", error.message, "Try again", () =>
          list(true),
        ),
      );
    }
    icons();
  }

  async function menu(place) {
    const current = ++generation;
    navigate("explore");
    const back = button("All kitchens", () => list(true), "quiet-link");
    back.prepend(icon("arrow-left"));
    const head = element("div", "", "browse-head menu-head");
    head.append(
      back,
      element("h1", place.name),
      element(
        "p",
        place.cuisine + " · " + getCity() + " · ★ " + place.rating.toFixed(1),
      ),
    );
    const count = element("h2", "Finding dishes…", "results-count");
    count.setAttribute("role", "status");
    const dishes = element("div", "", "menu-dishes");
    panel.replaceChildren(head, count, dishes);
    head.querySelector("h1").tabIndex = -1;
    head.querySelector("h1").focus({ preventScroll: true });
    icons();
    try {
      const data = await api(
        queryPath("/api/restaurants/" + encodeURIComponent(place.id) + "/menu"),
      );
      if (current !== generation) return;
      if (!data.restaurants[0]?.is_open) {
        count.textContent = "This kitchen is closed.";
        return;
      }
      count.textContent =
        data.dishes.length +
        (data.dishes.length === 1 ? " matching dish" : " matching dishes");
      dishes.replaceChildren(...data.dishes.map((d) => dishCard(d, addOne)));
      if (!data.dishes.length)
        dishes.append(
          empty(
            "No matching dishes",
            "Your current filters and meal preferences apply here.",
            "Back to kitchens",
            () => list(true),
          ),
        );
    } catch (error) {
      if (current !== generation) return;
      count.textContent = "Couldn't load this menu";
      dishes.append(
        empty("Menu unavailable", error.message, "Try again", () =>
          menu(place),
        ),
      );
    }
    icons();
  }
  return { list, nearby, reset };
}
