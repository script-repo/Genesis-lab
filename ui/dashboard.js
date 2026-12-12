const $ = (id) => document.getElementById(id);
const fieldNames = ["cases", "calls", "minutes", "interval", "tokens"];
const esc = (value) =>
  String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
let state,
  selected,
  page = "Overview",
  first = true,
  revision = 0;
const modelLabel = (m) => (m === "offline-v1" ? "Offline demo" : m);
const date = (value) => new Date(value).toLocaleString();
async function api(path, data) {
  const response = await fetch(
    "/api/" + path,
    data === undefined
      ? {}
      : {
          method: "POST",
          headers: { "Content-Type": "application/json", "X-Genesis": "local" },
          body: JSON.stringify(data),
        },
  );
  if (!response.ok) {
    const reason = (await response.json().catch(() => ({}))).detail;
    throw Error(
      typeof reason === "string"
        ? reason
        : reason?.[0]?.msg || "Service unavailable",
    );
  }
  return response.json();
}
function report(error) {
  const form = document.querySelector("dialog[open] form");
  if (form) {
    let note = form.querySelector("[role=alert]");
    if (!note) {
      note = document.createElement("p");
      note.role = "alert";
      form.prepend(note);
    }
    note.textContent = error.message;
  } else $("error").textContent = error.message;
}
function act(fn) {
  return async (e) => {
    e.preventDefault();
    $("error").textContent = "";
    try {
      await fn(e);
    } catch (error) {
      report(error);
    }
  };
}
function show(id) {
  $(id).querySelector("[role=alert]")?.remove();
  $(id).showModal();
}
function options(list) {
  $("model").replaceChildren(...list.map((id) => new Option(id, id)));
}
function changeBackend() {
  $("connection").hidden = !$("backend").value;
  $("url").value =
    $("backend").value === "custom"
      ? "http://127.0.0.1:8081/v1"
      : $("backend").value;
  options([]);
}
function setup() {
  const cfg = state.settings;
  $("backend").value = cfg.url
    ? cfg.url.includes(":10100/inference/v1")
      ? "http://127.0.0.1:10100/inference/v1"
      : "custom"
    : "";
  changeBackend();
  if (cfg.url) {
    $("url").value = cfg.url;
    options([cfg.model]);
  }
  for (const key of fieldNames) if (cfg[key]) $(key).value = cfg[key];
  show("wizard");
}
$("backend").onchange = changeBackend;
$("url").oninput = () => options([]);
$("scan").onclick = act(async () => {
  const url = $("url").value;
  if (!url) throw Error("Enter a local base URL.");
  const models = await api("models", { url });
  if (!models.length) throw Error("No models available.");
  if (url === $("url").value) options(models);
});
$("config").onsubmit = act(async () => {
  const live = $("backend").value;
  if (live && !$("model").value)
    throw Error("Discover and select a model first.");
  const cfg = {
    url: live ? $("url").value : "",
    model: live ? $("model").value : "offline-v1",
  };
  for (const key of fieldNames) cfg[key] = Number($(key).value);
  await api("settings", cfg);
  revision++;
  state.settings = cfg;
  $("wizard").close();
  await refresh();
});
$("new").onclick = act(() => {
  const c = state.settings;
  if (!c.model) return setup();
  $("summary").textContent =
    modelLabel(c.model) +
    " · " +
    c.cases +
    " cases · " +
    c.calls +
    " calls maximum · " +
    c.minutes +
    " min";
  show("launch");
});
$("mission").onsubmit = act(async () => {
  selected = (
    await api("missions", {
      name: $("name").value,
      delay: Number($("delay").value),
    })
  ).id;
  $("launch").close();
  $("mission").reset();
  await navigate("Overview");
});
$("settings").onclick = act(setup);
document
  .querySelectorAll("[data-close]")
  .forEach((btn) => (btn.onclick = () => btn.closest("dialog").close()));
function navigate(next) {
  page = next;
  document
    .querySelectorAll("[data-page]")
    .forEach(
      (btn) => (btn.ariaCurrent = btn.dataset.page === page ? "page" : null),
    );
  $("crumb").textContent = page;
  $("title").textContent = page === "Overview" ? "Mission Control" : page;
  $("overview").hidden = page !== "Overview";
  $("all").hidden = page !== "Overview";
  return refresh();
}
document
  .querySelectorAll("[data-page]")
  .forEach((btn) => (btn.onclick = act(() => navigate(btn.dataset.page))));
$("all").onclick = act(() => navigate("Experiments"));
$("picker").onchange = act(() => {
  selected = $("picker").value;
  return navigate("Overview");
});
function table(cols, rows) {
  return rows.length
    ? "<table><thead><tr>" +
        cols.map((c) => "<th>" + c + "</th>").join("") +
        "</tr></thead><tbody>" +
        rows
          .map(
            (row) =>
              "<tr>" + row.map((x) => "<td>" + x + "</td>").join("") + "</tr>",
          )
          .join("") +
        "</tbody></table>"
    : "<p>No records yet.</p>";
}
function details(job, rows) {
  let wins = 0;
  const rates = rows.map((row, i) => {
    wins += Number(row.hits === 12);
    return wins / (i + 1);
  });
  const memory = rows.filter((r) => r.example && !r.revoked);
  const cards = [
    ["Cases scored", rows.length + " / " + (job?.profile.cases ?? "—")],
    ["Perfect scores", wins],
    ["Verified examples", memory.length],
    ["Calls used", job ? job.calls + " / " + job.profile.calls : "—"],
  ];
  $("cards").innerHTML = cards
    .map(
      ([key, n]) =>
        '<div class="panel"><span class="secondary">' +
        key +
        '</span><div class="metric">' +
        n +
        "</div></div>",
    )
    .join("");
  const points = rates.map((r, i) => [
    4 + (492 * i) / Math.max(1, rates.length - 1),
    150 - 140 * r,
  ]);
  $("chart").innerHTML = rows.length
    ? '<div class="row"><span>12/12 matches</span><strong>' +
      Math.round(100 * rates.at(-1)) +
      "%</strong></div>" +
      '<svg aria-hidden="true" viewBox="0 0 500 160" preserveAspectRatio="none"><path d="M0 10H500M0 80H500M0 150H500" stroke="var(--divider)"/><polyline points="' +
      points.join(" ") +
      '" stroke="var(--accent)" fill="none" stroke-width="3"/><circle cx="' +
      points.at(-1)[0] +
      '" cy="' +
      points.at(-1)[1] +
      '" r="4" fill="var(--accent)"/></svg><div class="row secondary"><span>Case 1</span><span>Case ' +
      rows.length +
      "</span></div>"
    : "<p>" +
      (job
        ? "Waiting for the first scored case."
        : "Start a mission to see the share of cases with all 12 predictions correct.") +
      "</p>";
  const title = {
    Overview: "Recent experiments",
    Experiments: "All experiments",
    Missions: "Practice queue",
    Memory: "Verified practice examples",
  };
  $("listTitle").textContent = title[page];
  if (page === "Missions") {
    $("list").innerHTML = table(
      ["Mission", "Status", "Solver", "Calls", "Next eligible"],
      state.jobs.map((j) => [
        '<button data-id="' + j.study + '">' + esc(j.name) + "</button>",
        esc(j.status),
        esc(modelLabel(j.profile.model)),
        j.calls,
        ["running", "queued"].includes(j.status) ? date(1000 * j.due) : "—",
      ]),
    );
  } else if (page === "Memory") {
    $("list").innerHTML = table(
      [
        "Family",
        "Verified solution",
        "Source case",
        "Verified at",
        "Example ID",
      ],
      memory.reverse().map((r) => [
        r.family,
        esc(
          Object.entries(r.verified.solution)
            .filter(([k]) => k !== "family")
            .map(([k, v]) => k + " = " + v)
            .join(", "),
        ),
        r.sequence + 1,
        date(r.created),
        esc(r.example),
      ]),
    );
  } else {
    $("list").innerHTML = table(
      ["Case", "Family", "Matches", "Result", "Output tokens", "Scored at"],
      rows
        .slice(page === "Overview" ? -5 : 0)
        .reverse()
        .map((r) => [
          r.sequence + 1,
          r.family,
          r.hits + "/12",
          r.hits === 12 ? '<span class="ok">✓ Passed</span>' : "Missed",
          r.usage.completion_tokens ?? "—",
          date(r.created),
        ]),
    );
  }
}
$("list").onclick = act((e) => {
  if (e.target.dataset.id) {
    selected = e.target.dataset.id;
    return navigate("Overview");
  }
});
$("now").onclick = act(async (e) => {
  const action = e.target.dataset.action;
  if (
    !action ||
    (action === "stop" &&
      !confirm(
        "Stop this mission permanently? Completed results stay available.",
      ))
  )
    return;
  await api("missions/" + selected + "/" + action, {});
  await refresh();
});
function renderStatus(job) {
  if (!job) {
    $("now").textContent =
      "No mission selected · Configure the solver in Settings.";
    return;
  }
  const actions = ["running", "queued"].includes(job.status)
    ? ["pause", "stop"]
    : ["paused", "blocked"].includes(job.status)
      ? ["resume", "stop"]
      : [];
  const content =
    "<div><strong>" +
    esc(job.status.toUpperCase()) +
    "</strong> · " +
    esc(modelLabel(job.profile.model)) +
    (job.inflight ? " · Call in progress" : "") +
    (job.status === "queued" ? " · Eligible " + date(1000 * job.due) : "") +
    (job.message ? " · " + esc(job.message) : "") +
    "</div><div>" +
    actions
      .map(
        (a) =>
          '<button class="action" data-action="' +
          a +
          '">' +
          a[0].toUpperCase() +
          a.slice(1) +
          "</button>",
      )
      .join("") +
    "</div>";
  if ($("now").dataset.content !== content) {
    $("now").innerHTML = content;
    $("now").dataset.content = content;
  }
}
async function refresh() {
  const ticket = ++revision;
  const data = await api("state");
  if (ticket !== revision) return;
  state = data;
  const job = data.jobs.find((j) => j.study === selected) || data.jobs[0];
  selected = job?.study;
  const rows = job ? await api("details/" + selected) : [];
  if (ticket !== revision) return;
  $("health").textContent =
    Date.now() / 1000 - data.heartbeat < 140
      ? "● Worker online"
      : "○ Check worker";
  const labels = JSON.stringify(data.jobs.map((j) => [j.name, j.study]));
  if ($("picker").dataset.labels !== labels) {
    $("picker").replaceChildren(
      ...data.jobs.map((j) => new Option(j.name, j.study)),
    );
    $("picker").dataset.labels = labels;
  }
  $("picker").hidden = !job;
  $("picker").value = selected;
  renderStatus(job);
  details(job, rows);
  if (first && !data.settings.model) setup();
  first = false;
}
async function resources() {
  const d = await api("resources");
  function bar(label, value, detail) {
    return (
      '<div class="row"><span>' +
      label +
      "</span><b>" +
      detail +
      '</b></div><progress aria-label="' +
      label +
      '" max="100" value="' +
      value +
      '"></progress>'
    );
  }
  $("resources").innerHTML =
    bar("CPU", d.cpu, d.cpu + "%") +
    bar("RAM", d.ram, d.ram + "% of " + d.gb + " GiB") +
    (d.gpu
      ? bar(
          "GPU memory",
          (100 * d.gpu[0]) / d.gpu[1],
          d.gpu[0] + " / " + d.gpu[1] + " MiB",
        ) +
        "GPU " +
        d.gpu[2] +
        "% · " +
        d.gpu[3] +
        " °C"
      : "<p>GPU telemetry unavailable</p>") +
    '<div class="row"><span>Free disk</span>' +
    d.free +
    " GiB</div>";
}
function poll() {
  refresh().catch(() => {
    $("health").textContent = "○ Disconnected";
  });
}
poll();
setInterval(poll, 2000);
resources().catch(report);
setInterval(() => resources().catch(report), 10000);
