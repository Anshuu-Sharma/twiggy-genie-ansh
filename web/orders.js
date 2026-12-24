import { button, element, icon, rupees } from "./ui.js";
const stages = [
  ["PLACED", "Placed"],
  ["ACCEPTED", "Accepted"],
  ["PREPARING", "Preparing"],
  ["OUT_FOR_DELIVERY", "Out for delivery"],
  ["DELIVERED", "Delivered"],
];
export const isActive = (status) =>
  stages.slice(0, -1).some(([key]) => key === status);
export const canCancel = (status) =>
  status === "PLACED" || status === "ACCEPTED";
const stageName = (status) =>
  stages.find(([key]) => key === status)?.[1] || "Cancelled";
export function updateTicket(ticket, order) {
  if (ticket.dataset.status === order.status) return;
  ticket.dataset.status = order.status;
  const status = ticket.querySelector(".status");
  status.textContent = stageName(order.status);
  const timeline = ticket.querySelector("ol");
  timeline.replaceChildren();
  timeline.hidden = order.status === "CANCELLED";
  const at = stages.findIndex(([key]) => key === order.status);
  if (at >= 0)
    stages.forEach(([, label], index) => {
      const step = element("li", label);
      if (index <= at) step.classList.add("reached");
      if (index === at) step.setAttribute("aria-current", "step");
      timeline.append(step);
    });
  const cancel = ticket.querySelector("[data-cancel]");
  if (cancel) cancel.hidden = !canCancel(order.status);
}
export function orderTicket(order) {
  const ticket = element("section", "", "receipt order-ticket");
  ticket.dataset.order = order.order_id;
  const head = element("div", "", "receipt-top");
  head.append(
    element("span", "Order tracking", "section-mark"),
    element("span", "", "status"),
  );
  const progress = element("ol", "", "timeline");
  progress.setAttribute("aria-label", "Delivery progress");
  const detail = element("details", "", "bill-detail");
  detail.append(element("summary", order.order_id + " · Order details"));
  order.cart.items.forEach((i) => detail.append(billLine(i)));
  detail.append(element("p", order.address + ", " + order.city));
  ticket.append(
    head,
    element("h3", order.cart.restaurant),
    element("p", rupees(order.cart.total) + " · " + order.city, "secondary"),
    progress,
    detail,
  );
  updateTicket(ticket, order);
  return ticket;
}
function billLine(i) {
  const line = element("div", "", "bill-line");
  line.append(
    element("span", i.quantity + " × " + i.name),
    element("span", rupees(i.price * i.quantity)),
  );
  return line;
}
export function reviewTicket(result, confirmReview, reviewAgain) {
  const q = result.preview;
  const ticket = element("section", "", "receipt review-ticket");
  ticket.dataset.quote = q.confirmation_id;
  ticket.dataset.expires = q.expires_at;
  ticket.dataset.version = q.version;
  const intro = element("div", "", "receipt-top");
  intro.append(
    element(
      "span",
      result.kind === "high_value"
        ? "Second confirmation"
        : "Review your order",
      "section-mark",
    ),
    icon("receipt-text"),
  );
  const delivery = element("p", "", "delivery-to");
  delivery.append(
    icon("map-pin"),
    document.createTextNode(q.address + ", " + q.city + " · " + q.eta + " min"),
  );
  const total = element("div", "", "bill-total");
  total.append(
    element("span", "Total to confirm"),
    element("strong", rupees(q.total)),
  );
  const action = button(
    result.kind === "high_value"
      ? "Yes, confirm " + rupees(q.total)
      : "Yes, place order",
    () => confirmReview(q.confirmation_id),
    "primary confirm",
  );
  const again = button(
    "Review current bag",
    reviewAgain,
    "outline refresh-quote",
  );
  again.hidden = true;
  const state = element("small", "", "review-state");
  ticket.append(
    intro,
    element("h3", q.restaurant),
    ...q.items.map(billLine),
    delivery,
    element("p", "Checked at preview · Diet, declared allergens, meal limits and kitchen availability", "match-note"),
    total,
    action,
    state,
    again,
  );
  return ticket;
}
export function updateReviews(activeId, cart) {
  const tickets = [...document.querySelectorAll("[data-quote]")];
  for (const [i, ticket] of tickets.entries()) {
    const expired = Number(ticket.dataset.expires) <= Date.now() / 1000;
    const active =
      i === tickets.length - 1 &&
      !expired &&
      ticket.dataset.quote === activeId &&
      Number(ticket.dataset.version) === cart?.version;
    ticket.querySelector(".confirm").disabled = !active;
    ticket.querySelector(".review-state").textContent = active
      ? ""
      : expired
        ? "This review has expired."
        : "This review is closed.";
    ticket.querySelector(".refresh-quote").hidden =
      active || i !== tickets.length - 1 || !cart?.items.length;
  }
}
