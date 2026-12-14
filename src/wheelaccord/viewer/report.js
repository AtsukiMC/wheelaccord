"use strict";

const $ = id => document.getElementById(id);
const data = JSON.parse($("data").textContent);
const locked = data.source === "uv.lock";
const reports = locked ? data.reports : data;
const differences = reports.filter(item => item.status === "differ");
const initial = (locked && differences[0]) || reports[0];
let report;
let rows;
let addressTimer;
let lastSelection = -Infinity;

function node(tag, text, className) {
  const item = document.createElement(tag);
  if (text !== undefined) item.textContent = text;
  if (className) item.className = className;
  return item;
}

function svg(tag, attrs) {
  const item = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [key, value] of Object.entries(attrs)) item.setAttribute(key, value);
  return item;
}

const pin = record => record.project + "==" + record.version;
const fromAddress = () => reports.find(item => pin(item) === location.hash.slice(1)) || initial;
const color = id => "var(--group-" + ((Number(id.slice(1)) - 1) % 6 + 1) + ")";
const searchable = value => value.toLowerCase().replace(/[-_.]+/g, "-");

function showReleases() {
  const query = searchable($("release-search").value.trim()).split(/\s+/);
  const status = $("result-filter").value;
  const list = document.createDocumentFragment();
  let count = 0;
  for (const item of reports) {
    if (status && item.status !== status) continue;
    const key = searchable(pin(item));
    if (!query.every(word => key.includes(word))) continue;
    const button = node("button");
    if (item === report) button.setAttribute("aria-current", "true");
    button.append(node("code", pin(item)), node("span", item.wheel_count + " wheels"),
      node("strong", item.status === "agree" ? "Agree" : "Differ", item.status));
    button.addEventListener("click", () => chooseRelease(item));
    list.append(button);
    count++;
  }
  if (!count) list.append(node("p", "No matching releases. Try a different name or result."));
  $("release-list").replaceChildren(list);
  $("release-list").scrollTop = 0;
  $("release-count").textContent = count + " of " + reports.length + " releases";
}

function chooseRelease(item) {
  $("release-browser").close();
  if (item !== report) {
    showReport(item);
    // Group rapid selections into one history entry. Excessive navigation
    // can also prevent browsers from starting a JSON download.
    const now = performance.now();
    clearTimeout(addressTimer);
    if (now - lastSelection < 350) addressTimer = setTimeout(updateAddress, 350);
    else updateAddress();
    lastSelection = now;
  }
  $("title").focus({ preventScroll: true });
}

function updateAddress() {
  try {
    // Avoid queuing a hashchange for our own update. An older event could
    // otherwise roll back a newer selection before it reaches the address.
    const fragment = "#" + pin(report);
    if (location.hash !== fragment) history.pushState(null, "", fragment);
  } catch (error) {
    if (error.name !== "SecurityError") throw error;
  }
  $("history-note").hidden = fromAddress() === report;
}

function setupBrowser() {
  if (reports.length < 2) return;
  $("chooser").hidden = false;
  $("browse-count").textContent = "Browse " + reports.length + " releases";
  $("result-filter").add(new Option("All results", ""));
  $("result-filter").add(new Option("Differ (" + differences.length + ")", "differ"));
  $("result-filter").add(new Option("Agree (" + (reports.length - differences.length) + ")", "agree"));
  $("chooser").addEventListener("click", () => {
    $("release-search").value = "";
    $("result-filter").value = "";
    showReleases();
    $("release-browser").showModal();
    $("release-search").focus();
  });
  $("close").addEventListener("click", () => $("release-browser").close());
  $("release-search").addEventListener("input", showReleases);
  $("result-filter").addEventListener("change", showReleases);
  $("release-search").addEventListener("keydown", event => {
    if (event.isComposing) return;
    const first = $("release-list").querySelector("button");
    if (event.key === "Enter") first?.click();
    if (event.key === "ArrowDown" && first) {
      event.preventDefault();
      first.focus();
    }
  });
  $("release-list").addEventListener("keydown", event => {
    if (!["ArrowUp", "ArrowDown"].includes(event.key)) return;
    event.preventDefault();
    if (event.key === "ArrowDown") event.target.nextElementSibling?.focus();
    else (event.target.previousElementSibling || $("release-search")).focus();
  });
}

function groupLabel(id) {
  const label = node("span", id, "group");
  const dot = svg("svg", { width: 10, height: 10, "aria-hidden": true });
  dot.append(svg("circle", { cx: 5, cy: 5, r: 5, fill: color(id) }));
  label.prepend(dot);
  return label;
}

function platform(tag) {
  if (tag.startsWith("macosx")) return "macOS";
  if (tag.startsWith("win")) return "Windows";
  if (/^(manylinux|musllinux|linux_)/.test(tag)) return "Linux";
  if (tag === "any") return "Any platform";
  return "Other";
}

function platforms(wheel) {
  return wheel.filename.slice(0, -4).toLowerCase().split("-").pop().split(".").map(platform);
}

function distribution() {
  const total = report.wheel_count;
  $("ring").replaceChildren();
  $("legend").replaceChildren();
  let index = 0;
  for (const group of report.groups) {
    const count = group.wheels.length;
    // Each segment corresponds to one file; merge small slices on larger releases.
    const stride = total <= 80 ? 1 : count;
    for (let start = 0; start < count; start += stride) {
      const gap = Math.min(0.09, total * 0.004);
      $("ring").append(svg("circle", {
        cx: 64, cy: 64, r: 53, fill: "none", stroke: color(group.id), "stroke-width": 16,
        pathLength: total, "stroke-dasharray": [stride - gap, total - stride + gap].join(" "),
        "stroke-dashoffset": -(index + gap / 2), transform: "rotate(-90 64 64)"
      }));
      index += stride;
    }
    const kinds = [...new Set(group.wheels.flatMap(platforms))].sort().join(", ");
    const button = node("button");
    button.title = "Show files in " + group.id;
    button.append(groupLabel(group.id), node("span", kinds), node("b", count));
    button.addEventListener("click", () => {
      $("group").value = group.id;
      $("search").value = "";
      showFiles();
      $("wheels").scrollIntoView();
      $("group").focus({ preventScroll: true });
    });
    $("legend").append(button);
  }
  const number = svg("text", { x: 64, y: 66 });
  number.textContent = total;
  const label = svg("text", { x: 64, y: 84, class: "small" });
  label.textContent = "WHEELS";
  $("ring").append(number, label);
}

function declarations() {
  const map = new Map();
  function add(field, value, id) {
    const key = field + " " + value;
    if (!map.has(key)) map.set(key, { field, value, groups: new Set() });
    map.get(key).groups.add(id);
  }
  for (const group of report.groups) {
    if (group.requires_python) add("Requires-Python", group.requires_python, group.id);
    for (const name of group.provides_extra) add("Provides-Extra", name, group.id);
    for (const req of group.requires_dist) add("Requires-Dist", req, group.id);
  }
  return [...map.values()].sort((a, b) =>
    a.field.localeCompare(b.field, "en") || a.value.localeCompare(b.value, "en"));
}

function showMatrix() {
  const ids = report.groups.map(group => group.id);
  const compact = ids.length > 8;
  const query = searchable($("declaration-search").value.trim());
  const visible = rows.filter(row =>
    (!$("changed").checked || row.groups.size !== ids.length) &&
    (!query || searchable(row.field + " " + row.value).includes(query)));
  const table = node("table");
  const heading = table.createTHead().insertRow();
  heading.append(node("th", "Metadata field"));
  if (compact) heading.append(node("th", "Present in"));
  else for (const id of ids) {
    const cell = node("th");
    cell.scope = "col";
    cell.append(groupLabel(id));
    heading.append(cell);
  }
  const body = table.createTBody();
  for (const entry of visible) {
    const row = body.insertRow();
    const field = node("th");
    field.scope = "row";
    field.append(node("span", entry.field, "field"), node("code", entry.value));
    row.append(field);
    if (compact) row.insertCell().textContent = [...entry.groups].join(", ");
    else for (const id of ids) {
      const present = entry.groups.has(id);
      const cell = node("td", present ? "✓" : "—", present ? "present" : "absent");
      const state = present ? "Declared" : "Absent";
      cell.title = state;
      cell.setAttribute("aria-label", state);
      row.append(cell);
    }
  }
  if (visible.length) $("matrix").replaceChildren(table);
  else $("matrix").replaceChildren(node("p", rows.length
    ? "No declarations match these filters." : "No declarations in these three fields."));
  $("matrix-count").textContent = visible.length + " of " + rows.length + " declarations" +
    (compact ? " · Groups listed where present" : " · ✓ Declared    — Absent");
}

function showExample() {
  const target = $("impact");
  target.replaceChildren();
  const example = report.examples[Number($("example").value)];
  if (!example) {
    if (report.status === "agree") {
      target.append(node("p", "The declarations agree."),
        node("p", "All wheels have the same normalized dependencies, extras and Python constraints. " +
          "Other metadata and wheel contents can still differ."));
    } else {
      target.append(node("p", "The declarations differ."),
        node("p", "No marker example is available. The sampled environments may not " +
          "cover these wheels or reveal a change. Review the differing fields."));
    }
    return;
  }
  const env = example.environment;
  const group = example.target_group;
  const other = example.other_group;
  const platformName = env.platform_system === "Darwin" ? "macOS" : env.platform_system;
  target.append(node("p", "If a lock uses " + other + " for " + group),
    node("p", "CPython " + env.python_full_version + " · " + platformName + " " +
      env.platform_machine + (env.extra ? " · [" + env.extra + "]" : "")));
  if (!example.other_accepts_python) target.append(node("p", other + " excludes this Python version."));
  if (!example.other_declares_extra) target.append(node("p", other + " does not declare [" + env.extra + "]."));
  for (const [id, entries] of [[group, example.target_only], [other, example.other_only]]) {
    if (!entries.length) continue;
    target.append(node("span", "Active only in " + id, "field"));
    for (const entry of entries) target.append(node("code", entry));
  }
  const details = node("details");
  details.append(node("summary", "Example inputs"), node("code", example.wheel),
    node("code", Object.entries(env).map(([key, val]) => key + " = " + JSON.stringify(val)).join("\n")));
  target.append(node("p", "Both groups use the same synthetic environment. No packages were installed.", "caption"), details);
}

function showFiles() {
  const query = $("search").value.trim().toLowerCase();
  const files = document.createDocumentFragment();
  let count = 0;
  for (const group of report.groups) {
    if ($("group").value && $("group").value !== group.id) continue;
    for (const wheel of group.wheels) {
      if (!wheel.filename.toLowerCase().includes(query)) continue;
      const details = node("details");
      const summary = node("summary");
      summary.append(groupLabel(group.id), node("code", wheel.filename));
      const digest = node("p");
      digest.append(node("span", "METADATA · SHA-256", "hash"), node("code", wheel.metadata_sha256));
      if (wheel.metadata_url && wheel.metadata_url.startsWith("https://files.pythonhosted.org/packages/")) {
        const link = node("a", "Open PyPI metadata ↗");
        link.href = wheel.metadata_url;
        link.target = "_blank";
        link.rel = "noreferrer";
        digest.append(link);
      }
      details.append(summary, digest);
      files.append(details);
      count++;
    }
  }
  if (!count) files.append(node("p", "No matching wheel files.", "caption"));
  $("files").replaceChildren(files);
  $("file-count").textContent = count + " / " + report.wheel_count;
}

function showReport(item) {
  report = item;
  document.title = pin(report) + " · Wheel Accord";
  const equal = report.status === "agree";
  const pypi = report.source === "pypi";
  $("source").textContent = locked ? "uv.lock · PyPI wheels" : pypi ? "PyPI release" : "Local build";
  $("title").replaceChildren(report.project + " ", node("span", report.version));
  $("verdict").replaceChildren(
    node("strong", equal ? "Declarations agree." : "Declarations differ.", report.status),
    equal ? " All " + report.wheel_count + " wheels form one group." :
      " " + report.wheel_count + " wheels split into " + report.groups.length + " groups.");
  const hashes = new Set(report.groups.flatMap(group =>
    group.wheels.map(wheel => wheel.metadata_sha256))).size;
  const hashCount = hashes + " distinct METADATA hash" + (hashes > 1 ? "es" : "") + ". ";
  $("note").textContent = hashCount + (locked ?
    "Only wheels in uv.lock. Wheel hashes matched the PyPI index. One metadata file verified per advertised SHA-256." :
    pypi ? "Non-yanked wheels on PyPI. One metadata file verified per advertised SHA-256." :
    "Based on local files. No packages were installed or uploaded.");
  $("filter").hidden = equal;
  $("changed").checked = !equal;
  $("group").replaceChildren(new Option("All groups", ""));
  for (const group of report.groups) $("group").add(new Option(group.id, group.id));
  $("search").value = "";
  $("example-choice").hidden = report.examples.length < 2;
  $("example").replaceChildren();
  report.examples.forEach((item, index) => $("example").add(new Option(item.target_group, index)));
  $("impact-title").textContent = equal ? "Checks" : "Marker example";
  rows = declarations();
  $("find-declaration").hidden = rows.length <= 8;
  $("declaration-search").value = "";
  distribution();
  showMatrix();
  showExample();
  showFiles();
  for (const name of ["legend", "matrix"]) $(name).scrollTo(0, 0);
}

if (locked) {
  const total = reports.length;
  const summary = differences.length + " of " + total + " locked release" +
    (total === 1 ? "" : "s") + " with differences. ";
  $("lock-note").prepend(node("strong", summary, data.status));
  $("save").title = "Save the complete uv.lock comparison";
}
setupBrowser();
window.addEventListener("hashchange", () => {
  clearTimeout(addressTimer);
  $("history-note").hidden = true;
  if (fromAddress() === report) return;
  if ($("release-browser").open) $("release-browser").close();
  showReport(fromAddress());
  $("title").focus({ preventScroll: true });
});
$("changed").addEventListener("change", showMatrix);
$("declaration-search").addEventListener("input", showMatrix);
$("example").addEventListener("change", showExample);
$("group").addEventListener("change", showFiles);
$("search").addEventListener("input", showFiles);
$("save").addEventListener("click", () => {
  // A lock can cover only a subset of a PyPI release. Preserve its scope.
  const download = new Blob([JSON.stringify(locked ? data : report, null, 2) + "\n"], { type: "application/json" });
  const link = node("a");
  link.href = URL.createObjectURL(download);
  link.download = locked ? "uv.lock.wheelaccord.json" : report.project + "-" + report.version + ".wheelaccord.json";
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 30000);
});
showReport(fromAddress());
