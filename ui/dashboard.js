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
    if (e.target.closest("summary")) return;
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
  $("route").value = "fixed";
  $("training").value = "off";
  limits();
  show("launch");
});
$("mission").onsubmit = act(async () => {
  selected = (
    await api("missions", {
      name: $("name").value,
      mode:
        $("rounds").value === "-3"
          ? "workshop"
          : $("rounds").value === "-2"
            ? "curriculum"
            : $("rounds").value === "-1"
              ? "population"
              : $("route").value,
      training: $("training").value === "train",
      delay: Number($("delay").value),
      rounds: Math.max(0, Number($("rounds").value)),
    })
  ).id;
  $("launch").close();
  const training = $("training").value === "train";
  const evolving = Number($("rounds").value);
  $("mission").reset();
  await navigate(
    evolving === -2 || evolving === -3
      ? "Curriculum"
      : evolving === -1
        ? "Agents"
        : evolving
          ? "Evolution"
          : training
            ? "Routing"
            : "Overview",
  );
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
  return navigate(
    ["Routing", "Memory", "Agents", "Curriculum"].includes(page)
      ? page
      : "Overview",
  );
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
function details(job, rows, evolution) {
  let wins = 0;
  const rates = rows.map((row, i) => {
    wins += Number(row.hits === 12);
    return wins / (i + 1);
  });
  const memory = rows.filter((r) => r.example && r.verified && !r.revoked);
  const cards = [
    [
      "Cases scored",
      rows.length +
        " / " +
        (evolution ? evolution.rounds * 12 : (job?.profile.cases ?? "—")),
    ],
    ["Perfect scores", wins],
    job?.workshop
      ? ["Revision calls", rows.reduce((n, r) => n + (r.revised ? 1 : 0), 0)]
      : ["Verified examples", memory.length],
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
    Missions: "Mission queue",
    Evolution: "Strategy lineage",
    Agents: "Agent population",
    Curriculum: "Learning progress",
    Memory: "Shared practice memory",
    Routing: "Inference routing",
  };
  $("listTitle").textContent = title[page];
  if (page === "Routing" || page === "Agents" || page === "Curriculum") return;
  if (page === "Evolution") {
    renderEvolution(job, evolution);
    return;
  }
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
    return;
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
$("list").onclick = act(async (e) => {
  if (e.target.dataset.courseExtend === selected && selected) {
    if (
      confirm(
        "Continue with the saved settings and restart the time limit? Previous calls still count.",
      )
    ) {
      await api("curriculum/" + selected + "/extend", {});
      return refresh();
    }
  }
  if (e.target.dataset.layer) {
    layer = e.target.dataset.layer;
    return refresh();
  }
  if (e.target.dataset.memory) {
    const { memory, action, study } = e.target.dataset;
    if (study !== selected) return;
    return api("memory/" + study + "/" + memory + "/" + action, {}).then(
      refresh,
    );
  }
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
  const [rows, evolution] = job
    ? await Promise.all([
        api("details/" + selected),
        api("evolution/" + selected),
      ])
    : [[], null];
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
  details(job, rows, evolution);
  if (page === "Curriculum") {
    const course = job?.curriculum ? await api("curriculum/" + selected) : null;
    if (ticket === revision) renderCourse(job, course);
  }
  if (page === "Memory" && job?.curriculum) {
    $("list").innerHTML =
      "<p>The Curriculum tab shows this study’s strategy history. Formula examples stay separate.</p>";
    return;
  }
  if (page === "Agents") {
    const team = job?.population ? await api("population/" + selected) : null;
    if (ticket === revision) renderAgents(team);
  }
  if (page === "Memory") {
    const memory = job ? await api("memory/" + selected) : null;
    if (ticket === revision) renderMemory(memory);
  }
  if (page === "Routing") {
    const [config, learning] = await Promise.all([
      api("routing"),
      job ? api("learning/" + selected) : null,
    ]);
    if (ticket === revision) renderRouting(job, rows, config, learning);
  }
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

$("route").onchange = limits;
function limits() {
  const rounds = Number($("rounds").value);
  $("route").disabled = !!rounds || !state.settings.url;
  if ($("route").disabled) $("route").value = "fixed";
  const adaptive = $("route").value === "adaptive";
  $("trainingOptions").hidden = !adaptive || state.settings.cases < 48;
  $("trainingHint").hidden = !adaptive || state.settings.cases >= 48;
  if ($("trainingOptions").hidden) $("training").value = "off";
  $("privacy").hidden = $("route").value !== "hybrid";
  const required = 108 * rounds + 48;
  const low = rounds > 0 && state.settings.calls < required;
  $("mission").querySelector(".primary").disabled = Boolean(low);
  $("requirements").textContent =
    rounds === -3
      ? "Compare four methods on signals and grids. Try 16 cases and 32 calls. Only spare calls can fund revisions."
      : rounds === -2
        ? "Choose 12 cases for one cycle of numbers, words and lists. Every fourth visit to a subject tests it without a hint."
        : rounds === -1
          ? "Five solver strategies share one local model. One call per attempt. Allow at least eight cases to try both leads in every family."
          : rounds
            ? "12 practice cases per round replace the practice case setting. " +
              required +
              " calls required in Settings, plus optional retry allowance. " +
              (low ? "Increase your call limit first. " : "") +
              (!state.settings.url
                ? "Simulation injects controlled errors."
                : "Check the time limit for long runs.")
            : "";
}
$("rounds").onchange = limits;
let current, restoreId;
function lineage(e) {
  const width = e.population.length * 80;
  const links = e.population
    .flatMap((p, id) =>
      p.parents.map((parent, i) => {
        const a = 40 + parent * 80,
          b = 40 + id * 80;
        const h = 72 + (i ? 1 : -1) * (55 + Math.min(72, 12 * (id - parent)));
        return (
          '<path d="M' +
          a +
          " 72 Q" +
          (a + b) / 2 +
          " " +
          h +
          " " +
          b +
          ' 72" stroke="var(' +
          (i ? "--comparison" : "--control") +
          ')" ' +
          (i ? 'stroke-dasharray="4 3"' : "") +
          "/>"
        );
      }),
    )
    .join("");
  const nodes = e.population
    .map(
      (p, id) =>
        '<button aria-label="Inspect G' +
        id +
        '" title="' +
        esc(p.change) +
        '" class="gene ' +
        (id === e.active ? "elite" : "") +
        '" data-gene="' +
        id +
        '">G' +
        id +
        "</button>",
    )
    .join("");
  return (
    '<div class="tree" style="width:' +
    width +
    'px"><svg width="' +
    width +
    '" height="144" fill="none" stroke-width="2" aria-hidden="true">' +
    links +
    "</svg>" +
    nodes +
    "</div><small>Solid line · parent &nbsp; / &nbsp; Dashed line · crossover donor</small>"
  );
}
function renderEvolution(job, e) {
  current = e;
  if (!e) {
    $("list").innerHTML =
      "<p>Create an evolution mission to compare strategies. Set the call limit to at least 156 for one round.</p>";
    return;
  }
  const ancestor = new Set();
  for (let id = e.active; id; id = e.population[id].parents[0])
    ancestor.add(e.population[id].parents[0]);
  const checkpoints = e.population.map((p, id) => {
    const label =
      e.active === id
        ? "Active"
        : ancestor.has(id)
          ? "Ancestor"
          : e.contenders?.includes(id)
            ? "Testing"
            : "Archived";
    return [
      '<button data-gene="' + id + '">G' + id + " ↗</button>",
      p.parents.map((x) => "G" + x).join(" + ") || "Root",
      esc(p.change),
      label,
      esc(p.hash.slice(0, 8)),
    ];
  });
  const scores = e.history.flatMap((h, i) =>
    Object.entries(h.scores).map(([id, s]) => [
      h.outcome === "Audit" ? "Audit " + h.round : "Round " + h.round,
      "G" + id,
      s.passes + "/24",
      s.family.join(" / "),
      s.wins + " / " + s.losses,
      s.tokens ?? "Missing",
      s.points,
      s.seconds + " s",
      esc(s.reason ?? (Number(id) === h.parent ? "Incumbent" : "Baseline")),
    ]),
  );
  const status =
    e.phase +
    " · round " +
    e.round +
    " / " +
    e.rounds +
    (e.progress ? " · " + e.progress.join(" / ") + " calls" : "");
  const timeline = e.history
    .map(
      (h) => '<span class="node">' + h.outcome + " · G" + h.winner + "</span>",
    )
    .join(" → ");
  const extend =
    job.status === "completed" &&
    e.rounds < 4 &&
    job.profile.calls - job.calls >= 156
      ? '<button class="action" data-extend="true">Run another round</button>'
      : "";
  const html =
    '<div class="row"><p>' +
    (!job.profile.url ? "Simulation · " : "Local model · ") +
    esc(status) +
    "</p>" +
    extend +
    '<button class="action" data-replay="true">Verify replay</button></div>' +
    "<p><strong>G" +
    e.active +
    " active</strong> · " +
    e.population.length +
    " strategies · " +
    Math.round(e.diversity * 100) +
    "% mean gene difference</p>" +
    (job.profile.url
      ? ""
      : "<p>Simulated failures and token counts. Scores test the engine only.</p>") +
    '<div class="timeline">' +
    timeline +
    "</div>" +
    lineage(e) +
    table(
      ["Strategy", "Parents", "Mutation", "State", "Fingerprint"],
      checkpoints,
    ) +
    e.events
      .map(
        (x) =>
          "<p>Restored G" +
          x.to +
          " from G" +
          x.from +
          " · " +
          date(x.at * 1000) +
          "</p>",
      )
      .join("") +
    "<h3>Fitness and retention</h3><p>Family order: linear, quadratic, absolute, modulo. Wins and losses compare matched cases with the incumbent.</p>" +
    table(
      [
        "Panel",
        "Strategy",
        "Passed",
        "By family",
        "W / L",
        "Tokens",
        "Points",
        "Time",
        "Decision",
      ],
      scores,
    );
  if (
    $("list").dataset.rendered !== html ||
    !$("list").querySelector("[data-replay]")
  ) {
    $("list").innerHTML = html;
    $("list").dataset.rendered = html;
  }
}
$("list").addEventListener(
  "click",
  act(async (e) => {
    const button = e.target;
    if (button.dataset.extend) {
      if (
        confirm(
          "Start a new timed round and audit using the remaining call allowance?",
        )
      ) {
        await api("evolution/" + selected + "/extend", {});
        await refresh();
      }
      return;
    }
    if (button.dataset.replay) {
      const report = await api("evolution/" + selected + "?replay=true");
      button.textContent = report.verified + " panels verified";
      return;
    }
    if (!button.dataset.gene) return;
    restoreId = Number(button.dataset.gene);
    const p = current.population[restoreId];
    $("genome").innerHTML =
      "<h2>Strategy G" +
      restoreId +
      "</h2><p>" +
      esc(p.change) +
      "</p>" +
      table(
        ["Family", "Points", "Examples"],
        Object.entries(p.genes).map(([f, g]) => [
          f,
          g.extra ? 8 : 6,
          g.examples.length,
        ]),
      ) +
      "<p>Restore an ancestor after pausing or completing a run. A partial comparison is discarded. Spent calls remain charged.</p>";
    const job = state.jobs.find((j) => j.study === selected);
    let ancestor = current.active;
    while (ancestor && ancestor !== restoreId)
      ancestor = current.population[ancestor].parents[0];
    $("restore").disabled =
      ancestor !== restoreId ||
      restoreId === current.active ||
      job.inflight !== null ||
      !["completed", "paused", "blocked", "exhausted"].includes(job.status);
    show("checkpoint");
  }),
);
$("restore").onclick = act(async () => {
  await api("evolution/" + selected + "/rollback/" + restoreId, {});
  $("checkpoint").close();
  await refresh();
});
function poll() {
  refresh().catch(() => {
    $("health").textContent = "○ Disconnected";
  });
}
poll();
setInterval(poll, 2000);
resources().catch(report);
setInterval(() => resources().catch(report), 10000);

function renderRouting(job, rows, config, learning) {
  const routed = rows.filter((r) => r.plan);
  const models = new Map(),
    judges = new Map();
  for (const { plan, usage, hits } of routed) {
    const m = models.get(plan.model) ?? { count: 0, wins: 0, ms: 0 };
    m.count++;
    m.wins += Number(hits === 12);
    m.ms += usage.ms;
    models.set(plan.model, m);
    for (const j of plan.judges) {
      if (j.probability == null || plan.model !== job.profile.model) continue;
      const score = judges.get(j.engine) ?? { count: 0, error: 0, base: 0 };
      score.count++;
      score.error += (j.probability - Number(hits === 12)) ** 2;
      score.base += (plan.baseline - Number(hits === 12)) ** 2;
      judges.set(j.engine, score);
    }
  }
  $("list").innerHTML =
    "<p>" +
    (job
      ? esc(job.name) + " · " + esc(job.routing?.mode ?? "fixed") + " · "
      : "") +
    config.context +
    " current context budget · " +
    Object.keys(config.specialists).length +
    " specialist mappings · " +
    config.judges.length +
    " decision models</p>" +
    neuralPanel(job, learning) +
    "<h3>Shared allowances</h3>" +
    (config.pools.length
      ? table(
          [
            "Pool / model",
            "Policy",
            "Tokens used / held",
            "Available",
            "Cost ceiling used",
            "Resets",
            "Recovered",
          ],
          config.pools.map((p) => [
            esc(p.pool + " / " + p.model),
            esc(p.status),
            p.used + " / " + p.reserved,
            p.remaining,
            "$" + (p.cost_bound / 1e6).toFixed(6),
            date(p.reset * 1000),
            p.recoveries + " / " + p.requests,
          ]),
        )
      : "<p>External inference is off. Configure approved API pools in routing/local.toml to enable hybrid practice.</p>") +
    "<h3>Local performance</h3>" +
    table(
      ["Solver", "Passed", "Mean latency"],
      Array.from(models, ([name, m]) => [
        esc(name),
        m.wins + " / " + m.count,
        Math.round(m.ms / m.count) + " ms",
      ]),
    ) +
    "<h3>Decision benchmarks</h3><p>Lower Brier scores indicate more accurate forecasts on primary solver cases.</p>" +
    table(
      ["Engine", "Paired cases", "Brier", "Rule baseline"],
      Array.from(judges, ([name, m]) => [
        esc(name),
        m.count,
        (m.error / m.count).toFixed(3),
        (m.base / m.count).toFixed(3),
      ]),
    ) +
    "<h3>Decision history</h3>" +
    table(
      [
        "Case",
        "Solver",
        "Reason",
        "Primary forecast",
        "Judges",
        "Second opinion",
      ],
      routed
        .reverse()
        .map(({ plan: p, sequence, opinion: o }) => [
          sequence + 1,
          esc(p.model),
          esc(p.reason) + (p.network ? " · N" + p.network.number : ""),
          Math.round(p.confidence * 100) + "%",
          p.judges
            .map((j) =>
              esc(
                j.engine +
                  " " +
                  (j.status ??
                    j.choice +
                      " " +
                      Math.round(j.probability * 100) +
                      "% pass" +
                      (j.active ? " · active" : " · shadow")),
              ),
            )
            .join("<br>") || "—",
          esc(o ? o.provider + " · " + o.status : (p.denied ?? "—")),
        ]),
    );
}

function neuralPanel(job, state) {
  if (!state)
    return "<h3>Neural router</h3><p>Off · Choose Adaptive local with 48 or more cases to enable CPU training for a new mission.</p>";
  const label = state.revoked
    ? "Blocked · revoked evidence"
    : state.archived
      ? "Archived · destination validation required"
      : state.active
        ? "N" + state.active + " active"
        : "Rule baseline";
  const restore =
    ["completed", "paused", "exhausted"].includes(job.status) &&
    !job.inflight &&
    (state.enabled || state.active) &&
    !state.archived;
  return (
    '<div class="row"><h3>Neural router · ' +
    label +
    "</h3>" +
    (restore
      ? '<button class="action" id="undoLearning">Rollback &amp; freeze</button>'
      : "") +
    "</div>" +
    "<p>" +
    state.count +
    " primary outcomes · " +
    (state.enabled && !state.archived && !state.revoked
      ? "Next evaluation at " + state.next
      : "Training suspended") +
    " · Lower Brier is better</p>" +
    table(
      [
        "Checkpoint",
        "Train / test",
        "Candidate",
        "Rule",
        "Incumbent",
        "Decision",
      ],
      state.runs
        .slice()
        .reverse()
        .map((r) => [
          "N" + r.number,
          r.trained + " / " + r.tested,
          r.brier.toFixed(3),
          r.rule.toFixed(3),
          r.incumbent.toFixed(3),
          r.accepted ? "Accepted" : "Retained incumbent",
        ]),
    )
  );
}
$("list").addEventListener(
  "click",
  act(async (e) => {
    if (e.target.id !== "undoLearning") return;
    if (
      confirm(
        "Restore the previous neural checkpoint and stop training this mission?",
      )
    ) {
      await api("learning/" + selected + "/rollback", {});
      await refresh();
    }
  }),
);

let layer = "Semantic",
  lastMemoryView;
function renderMemory(data) {
  if (!data) {
    $("list").innerHTML = "<p>Choose a practice mission to inspect memory.</p>";
    return;
  }
  const active = data.facts.filter((f) => f.state === "active").length;
  const conflicts = data.facts.filter((f) => f.state === "conflict").length;
  const percent = (n) => Math.round(n * 100) + "%";
  const tabs =
    '<div class="memoryViews" role="group" aria-label="Memory type">' +
    ["Semantic", "Episodic", "Procedural"]
      .map(
        (name) =>
          '<button data-layer="' +
          name +
          '" aria-pressed="' +
          (layer === name) +
          '">' +
          name +
          "</button>",
      )
      .join("") +
    "</div>";
  const header =
    "<p>Shared by this study’s agents · " +
    active +
    " active · " +
    data.facts.filter((f) => f.state === "archived").length +
    " archived · " +
    conflicts +
    " conflicts</p>" +
    tabs;
  let content;
  if (layer === "Procedural")
    content =
      "<h3>Procedural memory</h3><p>Observed pass rates by measurement and example count. Confidence includes one prior pass and one prior miss.</p>" +
      table(
        ["Family", "Points", "Examples", "Passed", "Confidence"],
        data.methods.map((m) => [
          esc(m.family),
          m.points,
          m.examples,
          m.passes + " / " + m.trials,
          percent(m.confidence),
        ]),
      );
  else if (layer === "Episodic")
    content =
      "<h3>Episodic memory</h3><p>Most recent ten practice cases</p>" +
      table(
        ["Case", "Family", "Points", "Examples", "Matches"],
        data.episodes.map((e) => [
          e.case,
          esc(e.family),
          e.points,
          e.examples,
          e.hits + " / 12",
        ]),
      );
  else
    content =
      "<h3>Semantic memory</h3><p>Priority combines success after reuse with recency. " +
      (data.editable
        ? "Archive excludes an example from future retrieval. Restore makes it eligible for review again."
        : "Pause between practice cases to edit. Evolution evidence stays frozen.") +
      "</p>" +
      table(
        [
          "Case",
          "Family",
          "Solution",
          "Status",
          "Uses",
          "Priority",
          "Retrieval",
          "Example ID",
        ],
        data.facts.map((f) => {
          const archived = f.state === "archived";
          const action = archived ? "restore" : "archive";
          return [
            f.case,
            esc(f.family),
            f.solution
              ? esc(
                  Object.entries(f.solution)
                    .filter(([k]) => k !== "family")
                    .map(([k, v]) => k + " = " + v)
                    .join(", "),
                )
              : "—",
            esc(f.state),
            f.uses,
            f.state === "active" ? percent(f.priority) : "—",
            data.editable
              ? '<button class="action" data-study="' +
                esc(selected) +
                '" data-memory="' +
                esc(f.id) +
                '" data-action="' +
                action +
                '">' +
                (archived ? "Restore" : "Archive") +
                "</button>"
              : "—",
            esc(f.id),
          ];
        }),
      );
  const html = header + '<div class="memoryTable">' + content + "</div>";
  if ($("list").querySelector(".memoryViews") && lastMemoryView === html)
    return;
  lastMemoryView = html;
  $("list").innerHTML = html;
}

function renderAgents(team) {
  const list = $("list");
  if (!team) {
    list.innerHTML =
      "<p>Choose a population mission or start one with New mission → Run type → Agent population.</p>";
    return;
  }
  const label = (role) =>
    esc(role.replaceAll("_", " ").replace(/\b\w/g, (c) => c.toUpperCase()));
  const html =
    "<p>One model · Five solver strategies · " +
    team.events.length +
    " scored cases</p>" +
    table(
      ["Solver", "Cases", "12/12 passes", "Critic flags", "Method"],
      team.solvers.map((s) => [
        label(s.role),
        s.trials,
        s.passes,
        s.flags,
        esc(s.method),
      ]),
    ) +
    "<h3 data-agents>Assignment history</h3><p>Versions track strategy changes for each solver and family. A flag means invalid output or a mismatch on visible points.</p>" +
    table(
      [
        "Case",
        "Family",
        "Lead",
        "Selection",
        "Version",
        "Points",
        "Examples",
        "Critic",
        "Matches",
      ],
      team.events
        .map((e, i) => [
          i + 1,
          label(e.family),
          label(e.lead),
          esc(e.reason),
          "v" + e.version,
          e.points,
          e.sources.length,
          esc(e.review),
          e.hits + "/12",
        ])
        .reverse(),
    ) +
    "<h3>Local coordination</h3><p>These roles run as code without extra model calls.</p>" +
    table(
      ["Role", "Responsibility"],
      team.support.map((s) => [label(s.role), esc(s.task)]),
    );
  if (list.dataset.team !== html || !list.querySelector("h3[data-agents]")) {
    list.innerHTML = html;
    list.dataset.team = html;
  }
}

function renderCourse(job, data) {
  if (job?.workshop && data) return renderWorkshop(job, data);
  const list = $("list");
  if (!data) {
    list.innerHTML =
      "<p>Choose a course or select New mission → Run type → Adaptive curriculum.</p>";
    return;
  }
  const tally = ([wins, n]) => (n ? wins + " / " + n : "—");
  const next = data.next;
  const end = ["completed", "exhausted"].includes(job.status);
  const more = end && data.events.length < 320 && job.calls < 500;
  const html =
    '<div class="row"><strong>' +
    (end && !more
      ? "Course limit reached"
      : end
        ? "Next if extended"
        : job.status === "cancelled"
          ? "Stopped"
          : "Next lesson") +
    (job.status === "cancelled" || (end && !more)
      ? ""
      : " · " +
        esc(next.domain) +
        " · Level " +
        next.level +
        " · " +
        (next.check ? "Unaided check" : "Practice")) +
    "</strong>" +
    (more
      ? '<button class="action" data-course-extend="' +
        job.study +
        '">Extend course</button>'
      : "") +
    "</div>" +
    (more
      ? "<p>In Settings, increase total cases and allow enough total calls. Keep the same model and URL. Then extend this course.</p>"
      : "") +
    "<p>Each level adds one operation. Scores show passes / attempts. Reuse counts practice with a hint from another subject.</p>" +
    table(
      ["Subject", "Last level", "Practice", "Unaided checks", "Reuse"],
      data.summary.map((r) => [
        esc(r.domain),
        r.practice[1] ? r.level : "—",
        tally(r.practice),
        tally(r.checks),
        tally(r.reuse),
      ]),
    ) +
    "<h3>Checks by level</h3><p>Compare the same subject at the same level. A dash means no checks yet. Invalid replies include incomplete or malformed answers across all attempts.</p>" +
    table(
      ["Subject", "Level 1", "Level 2", "Level 3", "Invalid replies"],
      data.summary.map((r) => [
        esc(r.domain),
        ...r.levels.map(tally),
        r.invalid,
      ]),
    ) +
    "<h3 data-course>Lesson history</h3><p>After three practice attempts, a check removes the hint. Pass it and at least two practices to move up. A missed check drops one level.</p>" +
    table(
      ["Case", "Subject", "Level", "Method", "Borrowed from", "Matches"],
      data.events
        .map((e, i) => [
          i + 1,
          esc(e.domain),
          e.level,
          e.check ? "Unaided check" : esc(e.strategy),
          e.source
            ? esc(data.events[e.source - 1].domain) + " #" + e.source
            : "—",
          e.invalid ? "Invalid" : e.hits + "/12",
        ])
        .reverse(),
    );
  if (list.dataset.course !== html || !list.querySelector("[data-course]")) {
    list.innerHTML = html;
    list.dataset.course = html;
  }
}

function renderWorkshop(job, data) {
  const list = $("list");
  const more =
    ["completed", "exhausted"].includes(job.status) &&
    data.events.length < 320 &&
    job.calls < 500;
  const ratio = (r) => (r.total ? r.passes + " / " + r.total : "—");
  const names = {
    direct: "Model alone",
    fixed: "Fixed swaps",
    search: "Adaptive search",
    skills: "Search + skills",
  };
  const rows = Object.entries(names).map(([id, name]) => {
    const a = data.all[id];
    return [
      name,
      ratio(a),
      ratio(data.checks[id]),
      ratio(data.shift[id]),
      a.rescued,
      a.lost,
      a.tested,
      a.calls,
      a.completion_tokens ?? "—",
      a.ms,
    ];
  });
  const html =
    '<div class="row"><h3 data-workshop>Workshop · ' +
    data.events.length +
    " cases</h3>" +
    (more
      ? '<button class="action" data-course-extend="' +
        job.study +
        '">Extend course</button>'
      : "") +
    "</div>" +
    (more
      ? "<p>Raise total cases and calls in Settings. Keep the same model and URL.</p>"
      : "") +
    "<p><strong>Selected on visible evidence</strong> · Passed " +
    ratio(data.selected.all) +
    " · Checks " +
    ratio(data.selected.checks) +
    " · Changed rule " +
    ratio(data.selected.shift) +
    "</p>" +
    "<p>Each method starts with the same model reply. Checks cannot add skills. Every second check changes the first operation. Recoveries and losses compare against the model alone.</p>" +
    table(
      [
        "Method",
        "Passed",
        "Checks",
        "Changed rule",
        "Recovered",
        "Lost",
        "Candidates",
        "Shared calls",
        "Output tokens",
        "Model ms",
      ],
      rows,
    ) +
    "<p>Calls and inference time overlap across methods. Use Overview for actual calls charged.</p>" +
    "<h3>Skill library · " +
    data.library.length +
    "</h3><p>Verified practice programs and their two-step prefixes. Versions group programs with the same prefix and length. Evidence counts successful practice cases containing the sequence.</p>" +
    table(
      [
        "Skill",
        "Subject",
        "Operations",
        "Version",
        "Previous",
        "Evidence",
        "Latest case",
      ],
      data.library.map((r) => [
        esc(r.id.slice(0, 8)),
        esc(r.domain),
        esc(r.steps.join(" → ")),
        "v" + r.version,
        esc(r.parent?.slice(0, 8) ?? "—"),
        r.passes,
        r.last,
      ]),
    ) +
    "<h3>Case history</h3><p>Expand a case to inspect the public checks and the best programs found. The final score uses twelve private inputs.</p>" +
    data.events
      .map((e, i) => {
        const trace = (group) =>
          table(
            ["Method", "Source", "Steps", "Visible matches", "Total error"],
            Object.entries(group).flatMap(([id, a]) =>
              a.trace.map((t) => [
                names[id],
                esc(t.source.slice(0, 8)),
                esc(t.steps.join(" → ") || "Invalid"),
                t.matches + "/6",
                t.distance ?? "—",
              ]),
            ),
          );
        return (
          '<details class="trial" data-case="' +
          (i + 1) +
          '"><summary>#' +
          (i + 1) +
          " · " +
          esc(e.domain) +
          " · Level " +
          e.level +
          " · " +
          (e.shift ? "Changed rule" : e.check ? "Check" : "Practice") +
          " · " +
          e.calls +
          " call" +
          (e.calls === 1 ? "" : "s") +
          " · " +
          e.hits +
          "/12 · " +
          names[e.chosen] +
          "</summary>" +
          (e.feedback
            ? "<p>First search</p>" +
              trace(e.first_search) +
              "<p>Revision feedback · " +
              esc(JSON.stringify(e.feedback)) +
              "</p>"
            : "") +
          trace(e.arms) +
          "<p>" +
          Object.entries(e.arms)
            .map(([id, a]) => names[id] + " " + a.hits + "/12")
            .join(" · ") +
          "</p></details>"
        );
      })
      .reverse()
      .join("");
  if (list.workshopHTML !== html || !list.querySelector("[data-workshop]")) {
    const open =
      list.dataset.study === job.study
        ? [...list.querySelectorAll("details[open]")].map((d) => d.dataset.case)
        : [];
    list.innerHTML = html;
    list.workshopHTML = html;
    list.dataset.study = job.study;
    for (const n of open)
      list.querySelector('[data-case="' + n + '"]')?.setAttribute("open", "");
  }
}
