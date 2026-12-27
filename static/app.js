const $ = (s) => document.querySelector(s),
  $$ = (s) => [...document.querySelectorAll(s)];
const paths = {
  spark: "M10 3Q11 11 19 12Q11 13 10 21Q9 13 1 12Q9 11 10 3ZM19 2V8M16 5H22",
  compass:
    "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M16 8l-2.5 5.5L8 16l2.5-5.5Z",
  orders: "M5 3l3 2 4-2 4 2 3-2v18l-3-2-4 2-4-2-3 2ZM9 9h6M9 13h5",
  bag: "M4 7H20L21 21H3ZM8 9V6a4 4 0 0 1 8 0v3",
  pin: "M20 10q0 5-8 12-8-7-8-12a8 8 0 1 1 16 0ZM15 10a3 3 0 1 1-6 0 3 3 0 1 1 6 0",
  down: "m6 9 6 6 6-6",
  up: "M12 20V4M5 11l7-7 7 7",
  arrow: "M5 19 19 5M6 5h13v13",
  person: "M16 8a4 4 0 1 1-8 0 4 4 0 1 1 8 0M4 21a8 7 0 0 1 16 0",
  mic: "M9 5a3 3 0 0 1 6 0v6a3 3 0 0 1-6 0ZM5 10v1a7 7 0 0 0 14 0v-1M12 18v4M9 22h6",
  sound: "M3 9h4l5-5v16l-5-5H3ZM16 8q4 4 0 8m3-11q7 7 0 14",
  shield: "M12 2 3 6q0 13 9 16Q21 19 21 6ZM8 12l3 3 5-6",
  leaf: "M20 3C16 7 3 2 4 15c1 7 17 9 16-12ZM3 21l11-11",
  clock: "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M12 6v6l4 2",
  settings:
    "M3 7H6m4 0h11M3 17h10m4 0h4M10 7a2 2 0 1 1-4 0 2 2 0 1 1 4 0M17 17a2 2 0 1 1-4 0 2 2 0 1 1 4 0",
  wallet: "M19 8V4H5a2 2 0 0 0 0 4h16v12H5q-2 0-2-2V6m18 6h-5v4h5",
};
const icon = (n) =>
  '<svg aria-hidden="true" class="ico" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round" fill="none"><path d="' +
  paths[n] +
  '"/></svg>';
$$("[data-i]").forEach((i) => (i.outerHTML = icon(i.dataset.i)));
const esc = (s) =>
  String(s).replace(/[&<>"']/g, (k) => "&#" + k.charCodeAt(0) + ";");
const profileNames = {
  veg: "Vegetarian",
  jain: "Jain",
  eggetarian: "Eggetarian",
  nonveg: "Non-veg",
};
let profile,
  cart,
  busy = false,
  voice = false,
  recorder,
  page = "chat",
  timeout,
  groupCode = location.hash.slice(1),
  joined = false;
const tracked = new Map();
function toast(msg) {
  const box = $("#toast");
  ($("#modal").open ? $("#modal") : document.body).append(box);
  box.textContent = msg;
  box.hidden = false;
  clearTimeout(timeout);
  timeout = setTimeout(() => (box.hidden = true), 4100);
}
async function api(path, body, method = body ? "POST" : "GET") {
  const r = await fetch("/api/" + path, {
    method,
    body: body ? JSON.stringify(body) : undefined,
    headers: { "Content-Type": "application/json" },
  });
  const v = await r.json();
  if (!r.ok)
    throw new Error(v.message || v.detail?.[0]?.msg || "Please try again.");
  return v;
}
function modal(title, html) {
  $("#title").textContent = title;
  $("#content").innerHTML = html;
  $("#modal").showModal();
}
$("#close").onclick = () => $("#modal").close();
function scroll() {
  const log = $("#log");
  log.scrollTop = log.scrollHeight;
}
function add(parent, cls, html = "") {
  const el = document.createElement("div");
  el.className = cls;
  el.innerHTML = html;
  parent.append(el);
  return el;
}
function hideWelcome() {
  $(".welcome").hidden = true;
}
function answer() {
  hideWelcome();
  return add(
    $("#log"),
    "bot",
    '<img src="/static/genie.svg" alt="Genie"><div class="answer"></div>',
  ).lastChild;
}
function showCart(c) {
  cart = c;
  const count = c.items.reduce((a, i) => a + i.quantity, 0);
  $$(".count,#mobileCart span").forEach((e) => (e.textContent = count));
  $("#cart").innerHTML = count
    ? `
 <div class="row"><b>${esc(c.restaurant)}</b><button class="link" data-ask="Clear cart">Clear</button></div>
 ${c.items.map((d) => `<div class="line"><b>${esc(d.name)}</b><div class="row"><span class="step"><button aria-label="Remove one" data-item="${d.dish_id}" data-num="${d.quantity - 1}">−</button>${d.quantity}<button aria-label="Add one" data-item="${d.dish_id}" data-num="${d.quantity + 1}">+</button></span><b>₹${d.line_total}</b></div></div>`).join("")}
 <div class="row"><b>Total</b><h2>₹${c.total}</h2></div>
 <p class="note">${icon("clock")} ${c.eta_minutes} min · ${esc(c.destination)}</p>
 <p class="note warn">${esc(c.warnings.join(" "))}</p>
 <button class="primary full" data-ask="Review cart">Review cart</button><div class="row"><button class="link" data-share>Share group link</button><button class="link" data-stop>Stop sharing</button></div>`
    : '<div class="empty"><img src="/static/bag.svg" alt=""><h3>Your cart is empty</h3><p>Ask Genie for a recommendation or explore menus nearby.</p><button class="outline" data-page="browse">Explore menus ' +
      icon("arrow") +
      "</button></div>";
}
async function refresh() {
  showCart(await api("cart"));
}
function brief(d) {
  return (
    esc(
      d.veg_type === "veg" ? "Veg" : d.veg_type === "egg" ? "Egg" : "Non-veg",
    ) +
    " · Spice " +
    d.spice_level +
    "/5 · " +
    (d.allergens.length
      ? "Contains " + esc(d.allergens.join(", ").replaceAll("_", " "))
      : "No listed allergens")
  );
}
function dish(d, group = false) {
  return `<div class="row"><div><b>${esc(d.name)}</b><small>${d.restaurant ? esc(d.restaurant) + " · " : ""}₹${d.price} · ${d.eta_minutes} min · ★ ${d.rating}</small><small>${brief(d)}</small></div><button class="outline" ${group ? "data-group" : d.option ? "data-option" : "data-add"}="${d.option || d.dish_id}">+ Add</button></div>`;
}
function ticket(p) {
  return `<h3>${esc(p.restaurant)} · ${p.eta_minutes} min</h3>${p.items.map((i) => `<div class="line"><div class="row"><b>${i.quantity} × ${esc(i.name)}</b><b>₹${i.line_total}</b></div><small>${brief(i)}</small></div>`).join("")}
 <div class="row"><b>Total</b><b>₹${p.total}</b></div><small>Deliver to ${esc(p.destination)}</small>
 <div class="actions"><button class="primary" data-ticket="${esc(p.ticket)}">${p.requires_second_confirmation ? "Yes, continue" : "Yes, place order"}</button><button class="outline" data-ask="No">Not now</button></div>`;
}
function statusHTML(o) {
  const i = [
    "PLACED",
    "ACCEPTED",
    "PREPARING",
    "OUT_FOR_DELIVERY",
    "DELIVERED",
  ].indexOf(o.status);
  return `<div class="row"><b>${esc(o.restaurant)}</b><b>₹${o.total}</b></div><small>${esc(o.order_id)}</small>
 <p class="note">${o.items.map((x) => x.quantity + " × " + esc(x.name)).join(", ")}</p>
 <b>${["Placed", "Accepted", "Preparing", "Out for delivery", "Delivered"][i] || "Cancelled"}</b>
 ${i >= 0 ? `<progress value="${i + 1}" max="5"></progress>` : ""}
 <div class="row"><small>${o.minutes_remaining ? o.minutes_remaining + " min remaining · simulated" : ""}</small>${[0, 1].includes(i) ? '<button class="link" data-cancel="' + o.order_id + '">Cancel order</button>' : ""}</div>`;
}
function watch(o, parent) {
  const el = add(parent, "status", statusHTML(o));
  el.dataset.order = o.order_id;
  if (
    !["CANCELLED", "DELIVERED"].includes(o.status) &&
    !tracked.has(o.order_id)
  ) {
    const stream = new EventSource("/api/orders/" + o.order_id + "/events");
    tracked.set(o.order_id, stream);
    stream.addEventListener("order", (e) => {
      const v = JSON.parse(e.data);
      $$(`[data-order="${v.order_id}"]`).forEach(
        (x) => (x.innerHTML = statusHTML(v)),
      );
      if (["CANCELLED", "DELIVERED"].includes(v.status)) {
        stream.close();
        tracked.delete(o.order_id);
      }
    });
  }
}
async function navigate(to) {
  page = to;
  $("#sidebar").classList.remove("open");
  for (const name of ["chat", "browse", "orders"])
    $("#" + name).hidden = name !== to;
  $$("nav button").forEach((b) =>
    b.classList.toggle("active", b.dataset.page === to),
  );
  if (to === "browse") await search("");
  if (to === "orders") {
    const rows = await api("orders"),
      list = $("#history");
    list.innerHTML = rows.length
      ? ""
      : '<p class="note">No orders yet. Your first one will appear here.</p>';
    rows.forEach((o) => watch(o, list));
  }
}
async function search(query) {
  const r = await api("restaurants?query=" + encodeURIComponent(query));
  $("#results").innerHTML =
    r.restaurants
      .map(
        (shop, i) =>
          `<details class="menu" ${i === 0 ? "open" : ""}><summary><div class="row">${esc(shop.name)} <span>★ ${shop.rating} ${icon("down")}</span></div><small>${esc(shop.cuisine)} · ${shop.distance_km} km · ${shop.dishes.length} options</small></summary>${shop.dishes.map((d) => dish(d)).join("")}</details>`,
      )
      .join("") ||
    '<p class="note">No matches with these preferences. Try a different dish or clear your current cart limits.</p>';
}
async function send(text, ticketId = null) {
  if (busy || !text.trim()) return;
  busy = true;
  $("#send").disabled = true;
  $("#message").value = "";
  await navigate("chat");
  hideWelcome();
  $$("[data-ticket],[data-option]").forEach((b) => (b.disabled = true));
  add($("#log"), "user-msg").textContent = text;
  const panel = answer(),
    trace = document.createElement("details");
  panel.append(trace);
  const summary = document.createElement("summary");
  trace.append(summary);
  summary.textContent = "Thinking…";
  const reply = document.createElement("p");
  panel.append(reply);
  let calls = 0;
  scroll();
  try {
    const r = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message: text, ticket: ticketId }),
    });
    if (!r.ok) throw new Error((await r.json()).message || "Please try again.");
    const reader = r.body.pipeThrough(new TextDecoderStream()).getReader();
    let buf = "";
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buf += value;
      const blocks = buf.split("\n\n");
      buf = blocks.pop();
      for (const block of blocks) {
        const [kind, line] = block.split("\n");
        const type = kind.slice(7),
          value = JSON.parse(line.slice(6));
        if (type === "tool")
          summary.textContent = value.name.replaceAll("_", " ") + "…";
        if (type === "trace") {
          calls++;
          add(trace, "").textContent =
            (value.ok ? "✓ " : "• ") + value.name + " — " + value.summary;
        }
        if (type === "text") {
          reply.textContent += value;
          trace.hidden = !calls;
          summary.textContent = calls + " tool call" + (calls === 1 ? "" : "s");
        }
        if (type === "cart") showCart(value);
        if (type === "preview") {
          showCart(value);
          add(panel, "ticket", ticket(value));
        }
        if (type === "options")
          add(panel, "menu", value.map((d) => dish(d)).join(""));
        if (type === "order") watch(value, panel);
      }
      scroll();
    }
    if (voice && window.speechSynthesis) {
      speechSynthesis.cancel();
      speechSynthesis.speak(new SpeechSynthesisUtterance(reply.textContent));
    }
  } catch (err) {
    reply.textContent = err.message + " Check your orders before retrying.";
    trace.hidden = true;
  } finally {
    busy = false;
    $("#send").disabled = false;
    await refresh();
    scroll();
  }
}
$("#composer").onsubmit = (e) => {
  e.preventDefault();
  send($("#message").value);
};
$("#search").onsubmit = (e) => {
  e.preventDefault();
  search($("#search input").value);
};
$("#mobileCart").onclick = () => $("#sidebar").classList.add("open");
$("#closeCart").onclick = () => $("#sidebar").classList.remove("open");
$("#speak").onclick = () => {
  voice = !voice;
  $("#speak").classList.toggle("active", voice);
  if (!voice) window.speechSynthesis?.cancel();
  toast(voice ? "Voice replies on" : "Voice replies off");
};
$("#mic").onclick = () => {
  const Speech = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!Speech)
    return toast("Voice input requires a supported browser and HTTPS.");
  if (recorder) {
    recorder.stop();
    return;
  }
  recorder = new Speech();
  recorder.lang = "en-IN";
  $("#mic").classList.add("active");
  recorder.onresult = (e) => {
    $("#message").value = e.results[0][0].transcript;
    $("#message").focus();
  };
  recorder.onend = () => {
    $("#mic").classList.remove("active");
    recorder = null;
  };
  recorder.onerror = () =>
    toast("Check your microphone permission or type your order.");
  recorder.start();
  toast("Listening… Review the text before sending.");
};
function options(items, value) {
  return Object.entries(items)
    .map(
      ([v, name]) =>
        `<option value="${esc(v)}" ${value === v ? "selected" : ""}>${esc(name)}</option>`,
    )
    .join("");
}
function settings() {
  const cities = [
    "Bengaluru",
    "Mumbai",
    "Delhi",
    "Hyderabad",
    "Pune",
    "Chennai",
  ];
  modal(
    "Your preferences",
    `
 <p class="note">${esc(profile.email || "Guest session · Sign in to use a saved profile.")}</p>
 <form id="settings"><label>City<select name="city">${options(Object.fromEntries(cities.map((c) => [c, c])), profile.city)}</select></label>
 <label>Delivery address<input required name="address" value="${esc(profile.address)}"></label>
 <details><summary>Delivery pin · optional</summary><p>Without a pin we estimate travel from the city centre.</p><div class="row"><input type="number" step="any" name="lat" placeholder="Latitude" value="${profile.lat ?? ""}"><input type="number" step="any" name="lng" placeholder="Longitude" value="${profile.lng ?? ""}"></div></details>
 <label>Diet<select name="diet">${options(profileNames, profile.diet)}</select></label>
 <label>Budget per order (₹)<input type="number" min="1" max="1000000" name="budget" required value="${profile.budget}"></label>
 <label>Avoid allergens</label><div class="checks">${["peanut", "tree_nut", "soy", "egg", "gluten", "dairy", "shellfish"].map((x) => `<label><input type="checkbox" name="allergens" value="${x}" ${profile.allergens.includes(x) ? "checked" : ""}>${x.replace("_", " ")}</label>`).join("")}</div>
 <button class="primary full">Save changes</button></form>
 <div class="row">${profile.kind === "member" ? '<button class="link" data-logout>Log out</button>' : '<button class="link" data-auth="login">Log in</button><button class="link" data-auth="signup">Sign up</button>'}<button class="link" data-token>Connect MCP</button></div>`,
  );
  $("#settings").onsubmit = async (e) => {
    e.preventDefault();
    const f = new FormData(e.target),
      p = Object.fromEntries(f);
    p.allergens = f.getAll("allergens");
    p.budget = +p.budget;
    for (const k of ["lat", "lng"]) p[k] = p[k] ? Number(p[k]) : null;
    try {
      const r = await api("profile", p, "PUT");
      $("#modal").close();
      await init();
      toast(r.removed ? "Incompatible items removed." : "Preferences updated");
      await navigate(page);
    } catch (err) {
      toast(err.message);
    }
  };
}
$("#edit").onclick = $("#account").onclick = $("#city").onclick = settings;
function auth(mode) {
  const title = mode === "login" ? "Log in" : "Sign up";
  modal(
    title,
    `<p class="note">You’ll switch to a separate cart. Guest history is separate from your account.</p><form id="login"><label>Email<input name="email" type="email" required></label><label>Password<input type="password" minlength="8" name="password" placeholder="8 or more characters" required></label><button class="primary full">${title}</button></form>`,
  );
  $("#login").onsubmit = async (e) => {
    e.preventDefault();
    const data = Object.fromEntries(new FormData(e.target));
    const { kind, email, ...prefs } = profile;
    data.profile = prefs;
    try {
      await api("auth/" + mode, data);
      location.reload();
    } catch (err) {
      toast(err.message);
    }
  };
}
async function copyBox(title, value) {
  modal(
    title,
    '<input class="full" readonly value="' +
      esc(value) +
      '"><p class="note">Share only with people or apps you trust.</p><button class="outline" id="copy">Copy</button>',
  );
  $("#copy").onclick = async () => {
    try {
      await navigator.clipboard.writeText(value);
      toast("Copied");
    } catch {
      $("#content input").select();
    }
  };
}
document.addEventListener("click", async (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  const d = b.dataset;
  try {
    if (d.page) await navigate(d.page);
    if (d.auth) auth(d.auth);
    if ("logout" in d) {
      await api("auth/logout", {});
      location.reload();
    }
    if (d.ask) await send(d.ask);
    if (d.ticket) await send("Yes", d.ticket);
    if (d.option) await send("Option " + d.option);
    if (d.add || d.item) {
      if (busy) return;
      const changed = await api("cart/items", {
        dish_id: d.item || d.add,
        mode: d.item ? "set" : "add",
        quantity: d.item ? Number(d.num) : 1,
        expected_version: cart.version,
      });
      showCart(changed);
      $$("[data-ticket]").forEach((t) => (t.disabled = true));
      toast("Cart updated");
    }
    if (d.cancel) {
      const o = await api("orders/" + d.cancel + "/cancel", {});
      $$(`[data-order="${o.order_id}"]`).forEach(
        (x) => (x.innerHTML = statusHTML(o)),
      );
      toast("Order cancelled");
    }
    if ("share" in d) {
      const v = await api("groups", {});
      await copyBox("Invite friends · 1 hour", location.origin + "/#" + v.code);
    }
    if ("stop" in d) {
      await api("groups", null, "DELETE");
      toast("Group link closed");
    }
    if (d.group) {
      await api("join", { code: groupCode, dish_id: d.group });
      toast("Added to the shared cart");
    }
    if ("token" in d) {
      const v = await api("tokens", {});
      await copyBox("Personal MCP token", v.token);
      $("#content").insertAdjacentHTML(
        "beforeend",
        '<p class="note">Use as a bearer token at ' +
          esc(location.origin) +
          '/mcp. Expires in 7 days.</p><button class="link" data-revoke>Revoke all assistant tokens</button>',
      );
    }
    if ("revoke" in d) {
      await api("tokens", null, "DELETE");
      $("#modal").close();
      toast("Tokens revoked");
    }
  } catch (err) {
    toast(err.message);
    await refresh();
  }
});
async function init() {
  try {
    profile = await api("profile");
  } catch {
    await api("guest", {});
    profile = await api("profile");
  }
  $("#city span").textContent = profile.city;
  $("#account").innerHTML = profile.email
    ? esc(profile.email[0].toUpperCase())
    : icon("person");
  $("#prefs").innerHTML =
    '<span class="chip green">' +
    icon("leaf") +
    profileNames[profile.diet] +
    '</span><span class="chip">₹' +
    profile.budget +
    " budget</span>" +
    profile.allergens
      .map(
        (a) => '<span class="chip">No ' + esc(a.replace("_", " ")) + "</span>",
      )
      .join("");
  const hour = Number(
    new Intl.DateTimeFormat("en-GB", {
      timeZone: "Asia/Kolkata",
      hour: "2-digit",
      hourCycle: "h23",
    }).format(new Date()),
  );
  const [time, idea] =
    hour < 11
      ? ["Breakfast", "dosa"]
      : hour < 16
        ? ["Lunch", "thali"]
        : hour < 18
          ? ["Snack", "street food"]
          : ["Dinner", "South Indian food"];
  $("#picks").innerHTML = [
    ["paneer", "Spicy & bold", "Show me something spicy"],
    ["dosa", time + " favourites", "Show me " + idea + " for " + time],
    ["salad", "Light & fresh", "Show me a light meal"],
  ]
    .map(
      ([img, title, prompt]) =>
        `<button class="pick" data-ask="${prompt}"><img alt="" src="/static/${img}.jpg"><span>${title} ${icon("arrow")}</span></button>`,
    )
    .join("");
  await refresh();
  if (groupCode && !joined) {
    try {
      const shop = await api("join", { code: groupCode });
      joined = true;
      modal(
        "Group · " + shop.name,
        '<p class="note">Add a dish to your friend’s cart. Only the host can check out.</p><div class="menu">' +
          shop.dishes.map((d) => dish(d, true)).join("") +
          "</div>",
      );
    } catch (e) {
      toast(e.message);
    }
  }
}
init().catch((e) => toast(e.message));
setInterval(() => {
  if (!document.hidden && !busy) refresh().catch(() => {});
}, 6500);
