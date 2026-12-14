"use strict";

const $ = id => document.getElementById(id);
const {projects, targets, pythons, date, selection} = JSON.parse($("data").textContent);
const names = Object.keys(projects).filter(name => projects[name].length);
const releases = names.reduce((n, name) => n + projects[name].length, 0);
const systems = {
  "windows-x64": "Windows x64", "windows-arm64": "Windows ARM64",
  "macos-arm64": "macOS · Apple silicon", "macos-x64": "macOS · Intel",
  "linux-x64": "Linux x64", "linux-arm64": "Linux ARM64"
};
const example = ["numpy==1.26.4", "pandas==2.2.3", "requests==2.34.2"];
const maxBytes = 256 * 1024;
const maxProjects = 200;
const strings = {
  en: {
    jump: "Results ↓", filter: "Hide matches in the table",
    offline: "Offline",
    title: "Find compatible wheels",
    lead: "See which Python versions have prebuilt packages for your platform.",
    platform: "Platform", entry: "Packages", clear: "Clear", open: "Open file", example: "Use example",
    help: "Paste a package name, a pip error or requirements.txt, including ranges like numpy>=1.26,<2. One package per line.",
    placeholder: "numpy==1.26.4\npandas",
    sample: "Example · Paste to replace",
    browse: n => `Browse ${n} packages`,
    source: "PyPI snapshot",
    scope: n => `${n} stable releases. Your input stays on this device.`,
    limits: "What does this check?",
    details: "File tags and Requires-Python for standard CPython x.y.0 on Windows, macOS 15 or Linux with glibc 2.36. A name alone checks the newest included stable version. Invalid, pre-release and withdrawn files are excluded.",
    privacy: "No network requests or installation. A missing wheel may still build from source. Use wheelaccord find for a live PyPI check.",
    library: "Add a package", search: "Search by name", close: "Close",
    count: n => `${n} found · Add the latest stable pin in this snapshot.`,
    matrix: "Wheel availability by Python version. Pick a version in the column headers.",
    package: "Package", yes: "Wheel found", no: "No match", unsure: "No data", latest: "latest",
    choose: py => `Check Python ${py}`,
    keep: "Keep your package versions",
    on: py => `All have wheels on Python ${py}.`,
    stay: py => `Keep Python ${py} and review changes`,
    other: py => `Alternatives for Python ${py}`,
    move: py => `View ${py} →`,
    save: "Save a reviewed copy", saved: "Download requested. Review the new file before installing.",
    report: "Save summary",
    caveat: "A wheel match does not guarantee installation or runtime compatibility.",
    empty: "Check a package", emptyHelp: "Enter a name, open a file or try the example.",
    error: "Can’t check this input",
    badLine: n => 'Line ' + n + ': use a package name, stable pin or range. URLs, markers and multi-line entries are skipped.',
    external: n => 'Line ' + n + ': external requirements or constraints (-r/-c) were not loaded. Check the referenced file separately.',
    partial: n => 'Partial results · ' + n + ' skipped',
    limited: "Skipped lines were not applied. Saving a revised file is disabled.",
    rangeMiss: "No wheel in this range",
    duplicate: n => `Duplicate package on line ${n}. Use one line per project.`,
    big: "Use UTF-8 text up to 256 KiB, with at most 200 packages.",
    invalid: "Use one plain UTF-8 file without encoding directives or control characters.",
    mixed: "Paste one pip error with a single package name or exact pin.",
    extracted: "Checking just the package identified by pip. The log is excluded from exports.",
    unknown: "Some versions aren’t in this snapshot",
    unknownHelp: "Check names and versions. A question mark means there is no verdict.",
    absent: "Outside this snapshot", none: "No alternative in this snapshot",
    ready: n => n === 1 ? "A wheel is available" : `All ${n} packages have wheels`,
    missing: n => n === 1 ? "1 wheel missing" : `${n} wheels missing`,
    stat: (found, total, system, py) => `${found} of ${total} match ${system} with Python ${py}.`,
    major: "Major version change", down: "Downgrade",
    approval: "Select each change to save a separate requirements file. Test the new versions together.",
    advice: "Suggestions only. Saving needs exact pins and an alternative for every missing wheel.",
    reportHeading: "Wheel Accord · Wheel availability", suggested: "Suggested for review",
    busy: "Reading file…"
  },
  ja: {
    jump: "結果へ ↓", filter: "表で一致したパッケージを隠す",
    offline: "オフライン",
    title: "対応する wheel を探す",
    lead: "ビルド済みのパッケージ（wheel）がある Python の版を調べます。",
    platform: "環境", entry: "パッケージ", clear: "クリア", open: "ファイルを開く", example: "入力例",
    help: "パッケージ名、pip のエラー、または requirements.txt の内容を貼り付けてください。numpy>=1.26,<2 のような範囲も、1行に1件ずつ調べられます。",
    placeholder: "numpy==1.26.4\npandas",
    sample: "入力例を表示中です。貼り付けると置き換わります。",
    browse: n => `収録パッケージ ${n} 件から選ぶ`,
    source: "PyPI データ",
    scope: n => `安定版 ${n} 件を収録。入力内容は外部に送信されません。`,
    limits: "判定の条件と制限",
    details: "通常版の CPython x.y.0 と、Windows、macOS 15、Linux（glibc 2.36）の組み合わせで、wheel のタグと Requires-Python を照合します。名前だけなら収録した最新の安定版を調べます。不正なデータ、開発版、取り下げられたファイルは除外しています。",
    privacy: "外部通信もインストールも行いません。wheel がなくてもソースからビルドできる場合があります。現在の PyPI を調べるには wheelaccord find を使ってください。",
    library: "パッケージを追加", search: "名前で検索", close: "閉じる",
    count: n => `${n} 件。選ぶと収録した最新の安定版を追加します。`,
    matrix: "Python の版ごとの wheel の有無。列の見出しで版を切り替えられます。",
    package: "パッケージ", yes: "あり", no: "該当なし", unsure: "データなし", latest: "最新",
    choose: py => `Python ${py} で調べる`,
    keep: "パッケージの版を変えずに調べる",
    on: py => `Python ${py} なら、すべての wheel がそろいます。`,
    stay: py => `Python ${py} のまま変更案を確認する`,
    other: py => `Python ${py} 向けの候補`,
    move: py => `${py} で見る →`,
    save: "変更したコピーを保存", saved: "ダウンロードを開始しました。インストール前に新しいファイルを確認してください。",
    report: "結果を保存",
    caveat: "依存関係の解決や、インストール後の動作は確認していません。",
    empty: "パッケージを指定してください", emptyHelp: "名前やファイルのほか、入力例でも試せます。",
    error: "入力を確認してください",
    badLine: n => n + ' 行目を除外しました。名前、安定版の固定、範囲指定に対応しています。URL、環境マーカー、複数行の指定は対象外です。',
    external: n => n + ' 行目の参照先（-r / -c）は読み込んでいません。参照先のファイルは別途開いて確認してください。',
    partial: n => n + ' 行を除いて照合しました',
    limited: "除外した行の条件は適用していません。変更版の保存はできません。",
    rangeMiss: "範囲内に対応する wheel がありません",
    duplicate: n => `${n} 行目のパッケージが重複しています。1件にまとめてください。`,
    big: "UTF-8 で 256 KiB 以内、200 パッケージまで指定できます。",
    invalid: "文字コード指定や制御文字のない UTF-8 のテキストファイルを1つ選んでください。",
    mixed: "パッケージ名か固定バージョンを含む pip のエラーを1件だけ貼り付けてください。",
    extracted: "pip が示したパッケージだけを確認します。保存する結果にログは含まれません。",
    unknown: "未収録のパッケージや版があります",
    unknownHelp: "名前と版を確認してください。「?」はデータ不足で判定できない箇所です。",
    absent: "収録外", none: "収録範囲に候補なし",
    ready: n => n === 1 ? "対応する wheel があります" : `${n} 件すべてに wheel があります`,
    missing: n => `${n} 件の wheel が見つかりません`,
    stat: (found, total, system, py) => `${system}・Python ${py} に対応するのは ${total} 件中 ${found} 件です。`,
    major: "メジャーバージョン変更", down: "ダウングレード",
    approval: "すべての変更を選ぶと別ファイルに保存できます。変更後は組み合わせて動作を確認してください。",
    advice: "保存には全件の固定バージョン指定と、不足するすべての wheel の代替候補が必要です。",
    reportHeading: "Wheel Accord · wheel の対応状況", suggested: "変更候補",
    busy: "読み込み中…"
  }
};

let lang = navigator.language.toLowerCase().startsWith("ja") ? "ja" : "en";
let t = strings[lang];
let raw = "";
let sample = false;
let reading = 0;
let saveText = "";
let reportText = "";
const canonical = text => text.toLowerCase().replace(/[._-]+/g, "-");
const validName = /^[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?$/;
const requirement = /^[ \t]*([a-zA-Z0-9_.-]+)(?:\[([a-zA-Z0-9_., \t-]+)\])?[ \t]*([<>=!~][^#]*)?$/;
const input = $("input");
const python = $("python");
const platform = $("platform");

function el(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function configure() {
  document.documentElement.lang = lang;
  document.title = "Wheel Accord · " + t.title;
  document.querySelectorAll("[data-t]").forEach(node => node.textContent = t[node.dataset.t]);
  for (const key of ["en", "ja"]) $(key).setAttribute("aria-pressed", String(lang === key));
  $("scope").textContent = t.scope(releases.toLocaleString(lang));
  $("browse-label").textContent = t.browse(names.length.toLocaleString(lang));
  $("date").textContent = date;
  $("date").dateTime = date;
  document.querySelector(".source details").dataset.snapshot = `PyPI · ${date} · ${$("scope").textContent}`;
  input.placeholder = t.placeholder;
  $("search").placeholder = t.search;
  render();
}

// Compare the numeric release segment of canonical PEP 440 stable versions.
// Keep the original spelling in the file, including trailing zeroes.
function versionKey(version) {
  const m = /^v?(?:(\d+)!)?(\d+(?:\.\d+)*)(?:\.post(\d+))?$/i.exec(version);
  if (!m) return null;
  const number = v => v.replace(/^0+(?=\d)/, "");
  const parts = m[2].split(".").map(number);
  while (parts.length > 1 && parts[parts.length - 1] === "0") parts.pop();
  return number(m[1] || "0") + "!" + parts.join(".") + (m[3] ? ".post" + number(m[3]) : "");
}

const indexed = new Map();
function position(name, version) {
  if (!Object.hasOwn(projects, name)) return -1;
  if (!version) return projects[name].length - 1;
  if (!indexed.has(name)) {
    indexed.set(name, new Map(projects[name].map(([v], i) => [versionKey(v), i])));
  }
  return indexed.get(name).get(versionKey(version)) ?? -1;
}

function hasWheel(mask, column) {
  // Bits 32–47 would be truncated by JavaScript's bitwise operators.
  const bit = platform.selectedIndex * pythons.length + column;
  return Math.floor(mask / 2 ** bit) % 2 === 1;
}

// Keep the epoch, release components and post number separate. A missing
// post segment sorts below post0. BigInt avoids rounding long components.
function parts(version) {
  const key = versionKey(version);
  if (!key) return null;
  const [epoch, tail] = key.split("!");
  const [release, post] = tail.split(".post");
  return {epoch: BigInt(epoch), release: release.split(".").map(BigInt), post: BigInt(post ?? "-1")};
}

function compareRelease(a, b) {
  if (a.epoch !== b.epoch) return a.epoch < b.epoch ? -1 : 1;
  for (let i = 0; i < Math.max(a.release.length, b.release.length); i++) {
    const x = a.release[i] ?? 0n;
    const y = b.release[i] ?? 0n;
    if (x !== y) return x < y ? -1 : 1;
  }
  return 0;
}

function condition(clause) {
  const match = /^(>=|<=|==|!=|~=|<|>)[ \t]*(\S+)$/.exec(clause.trim());
  if (!match) return null;
  const [, op, version] = match;
  const bound = parts(version);
  if (!bound) return null;
  const width = version.split("!").pop().toLowerCase().split(".post")[0].split(".").length;
  const prefix = width - 1;
  if (op === "~=" && prefix < 1) return null;
  return value => {
    const base = compareRelease(value, bound);
    const cmp = base || (value.post === bound.post ? 0 : value.post < bound.post ? -1 : 1);
    switch (op) {
      case "==": return cmp === 0;
      case "!=": return cmp !== 0;
      case ">=": return cmp >= 0;
      case "<=": return cmp <= 0;
      case "<": return cmp < 0;
      // >1.0 excludes post releases of 1.0 unless the bound is itself a post.
      case ">": return cmp > 0 && (base !== 0 || bound.post >= 0n);
      case "~=": return cmp >= 0 && bound.epoch === value.epoch &&
        Array.from({length: prefix}, (_, i) => i).every(i => (bound.release[i] ?? 0n) === (value.release[i] ?? 0n));
    }
  };
}

function rangeMatches(name, spec) {
  const rules = spec.split(",").map(condition);
  if (rules.some(rule => !rule)) return null;
  const rows = Object.hasOwn(projects, name) ? projects[name] : [];
  return rows.filter(([version]) => {
    const value = parts(version);
    return value && rules.every(rule => rule(value));
  }).reverse();
}

function matchingVersion(item, column) {
  return item.matches.find(([, mask]) => hasWheel(mask, column))?.[0];
}

function check(item, column) {
  if (item.index === -1) return "unsure";
  if (item.matches) return matchingVersion(item, column) ? "yes" : "no";
  return hasWheel(projects[item.name][item.index][1], column) ? "yes" : "no";
}

function alternative(item, column) {
  if (item.matches || check(item, column) !== "no") return null;
  const versions = projects[item.name];
  for (const step of [1, -1]) {
    for (let i = item.index + step; versions[i]; i += step) {
      if (hasWheel(versions[i][1], column)) {
        const version = versions[i][0];
        const major = value => versionKey(value).split(".")[0];
        return {version, major: major(item.version) !== major(version), down: step === -1};
      }
    }
  }
  return null;
}

function stripComment(line) {
  const hash = line.indexOf("#");
  const body = hash >= 0 && (!hash || /[ \t]/.test(line[hash - 1])) ? line.slice(0, hash) : line;
  return body.trim();
}

function pipError(lines) {
  const errors = new Set();
  for (const line of lines) {
    const error = /^\s*ERROR:\s+(?:No matching distribution found for |Could not find a version that satisfies the requirement )(.+)$/.exec(line);
    if (error) errors.add(error[1].trim().split(/ \(from /)[0]);
  }
  if (errors.size === 0) return null;
  const [query] = errors;
  if (errors.size !== 1 || query.includes("#") ||
      lines.some(line => requirement.test(stripComment(line)))) {
    throw new Error(t.mixed);
  }
  return query;
}

function parse(text) {
  if (text.length > maxBytes || new TextEncoder().encode(text).length > maxBytes) throw new Error(t.big);
  if (/[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\x85\u2028\u2029]|\r(?!\n)/.test(text)) throw new Error(t.invalid);
  let offset = Number(text.startsWith("\ufeff"));
  const lines = text.slice(offset).split("\n");
  const extracted = pipError(lines);
  const selected = extracted ? [extracted] : lines;
  const namesSeen = new Set();
  const items = [];
  const skipped = [];
  let continued = false;
  for (const [i, line] of selected.entries()) {
    const start = offset;
    offset += line.length + 1;
    const body = line.replace(/\r$/, "");
    if (i < 2 && /^[ \t]*#.*coding[:=]/.test(body)) throw new Error(t.invalid);
    const continuation = continued;
    continued = body.trimEnd().endsWith("\\");
    if (continued || continuation) {
      if (skipped.length >= maxProjects) throw new Error(t.big);
      skipped.push(t.badLine(i + 1));
      continue;
    }
    if (/^[ \t]*(?:#|$)/.test(body)) continue;
    const clean = stripComment(body);
    if (skipped.length >= maxProjects) throw new Error(t.big);
    const m = clean.length <= 512 && requirement.exec(clean);
    if (!m || /[^\x20-\x7e\t]/.test(body.split("#", 1)[0]) || !validName.test(m[1]) ||
        (m[2] && !m[2].split(",").every(e => validName.test(e.trim())))) {
      if (extracted) throw new Error(t.mixed);
      skipped.push(/^(?:-[rc]|--(?:constraint|requirement)\b)/.test(clean) ? t.external(i + 1) : t.badLine(i + 1));
      continue;
    }
    const name = canonical(m[1]);
    const spec = m[3] || "";
    const pin = /^==[ \t]*(\S+)$/.exec(spec);
    const pinned = Boolean(pin && versionKey(pin[1]));
    if (extracted && spec && !pinned) throw new Error(t.mixed);
    if (namesSeen.has(name)) throw new Error(t.duplicate(i + 1));
    if (items.length === maxProjects) throw new Error(t.big);
    const matches = spec && !pinned ? rangeMatches(name, spec) : undefined;
    if (matches === null) {
      skipped.push(t.badLine(i + 1));
      continue;
    }
    namesSeen.add(name);
    const index = matches ? matches.length - 1 : position(name, pin?.[1]);
    const version = matches ? spec : pinned ? pin[1] : (index < 0 ? "" : projects[name][index][0]);
    const at = pinned ? start + body.indexOf(version, body.indexOf("==") + 2) : null;
    items.push({name, version, pinned, index, at, matches});
  }
  return {items, skipped, extracted: Boolean(extracted)};
}

function choose(column) {
  python.selectedIndex = column;
  render();
  $("columns").querySelector("[aria-pressed=true]").focus({preventScroll: true});
}

function matrix(items) {
  const header = el("tr");
  header.append(el("th", t.package));
  pythons.forEach((py, i) => {
    const cell = el("th");
    cell.scope = "col";
    const button = el("button", py);
    button.setAttribute("aria-label", t.choose(py));
    button.setAttribute("aria-pressed", String(python.selectedIndex === i));
    button.onclick = () => choose(i);
    cell.append(button);
    header.append(cell);
  });
  $("columns").replaceChildren(header);
  $("rows").replaceChildren();
  const marks = {yes: "✓", no: "×", unsure: "?"};
  for (const item of items) {
    const row = el("tr");
    const label = el("th");
    label.scope = "row";
    label.append(el("code", item.name));
    if (item.matches) {
      const best = matchingVersion(item, python.selectedIndex);
      label.append(el("small", item.version + (best ? " → " + best : "")));
    } else if (item.version) label.append(el("small", item.version + (item.pinned ? "" : " · " + t.latest)));
    row.append(label);
    for (let i = 0; i < pythons.length; i++) {
      const state = check(item, i);
      const cell = el("td", undefined, state);
      if (i === python.selectedIndex) cell.classList.add("current");
      const icon = el("span", marks[state]);
      icon.setAttribute("aria-hidden", "true");
      cell.append(icon, el("span", t[state], "sr"));
      cell.title = `${item.name} · Python ${pythons[i]} · ${t[state]}`;
      row.append(cell);
    }
    $("rows").append(row);
  }
}

function revised(items) {
  let text = "";
  let cursor = 0;
  for (const item of items) {
    text += raw.slice(cursor, item.at) + item.proposal.version;
    cursor = item.at + item.version.length;
  }
  return text + raw.slice(cursor);
}

function review(items, editable) {
  $("review").hidden = items.length === 0;
  $("changes").replaceChildren();
  if (!items.length) return;
  const writable = editable && items.every(item => item.proposal);
  $("review-title").textContent = writable ? t.stay(python.value) : t.other(python.value);
  $("review-note").textContent = writable ? t.approval : t.advice;
  $("save").hidden = !writable;
  $("save").disabled = true;
  const checks = [];
  for (const item of items) {
    const line = el(writable ? "label" : "div", undefined, "change");
    const code = el("code", item.name + (item.version ? " " + item.version : ""));
    const next = item.proposal;
    if (writable) {
      const checkbox = el("input");
      checkbox.type = "checkbox";
      checks.push(checkbox);
      checkbox.onchange = () => {
        const ready = checks.every(child => child.checked);
        $("save").disabled = !ready;
        $("saved").hidden = true;
        saveText = ready ? revised(items) : "";
      };
      line.append(checkbox);
    }
    line.append(code);
    if (next) {
      code.append(" → ", el("b", next.version));
      if (next.major) line.append(el("strong", t.major));
      if (next.down) line.append(el("strong", t.down));
    } else {
      line.append(el("span", item.index < 0 ? t.absent : item.matches ? t.rangeMiss : t.none));
    }
    $("changes").append(line);
  }
}

function verdict(state, title, message) {
  $("verdict").dataset.state = state;
  $("verdict").textContent = title;
  $("message").textContent = message;
}

function render() {
  $("file-error").hidden = true;
  $("saved").hidden = true;
  $("filter").hidden = true;
  $("missing-only").checked = false;
  $("results").hidden = true;
  $("input-note").hidden = true;
  $("changes").replaceChildren();
  $("rows").replaceChildren();
  $("save").disabled = true;
  saveText = reportText = "";
  let parsed;
  try {
    parsed = parse(raw);
  } catch (error) {
    verdict("error", t.error, error.message);
    return;
  }
  const {items, extracted, skipped} = parsed;
  if (!items.length && skipped.length) return verdict("error", t.error, skipped[0]);
  if (!items.length) {
    verdict("empty", t.empty, t.emptyHelp);
    return;
  }
  const column = python.selectedIndex;
  const system = systems[platform.value];
  const failed = items.filter(item => check(item, column) !== "yes");
  const missingData = items.some(item => item.index < 0);
  for (const item of failed) item.proposal = alternative(item, column);
  const stat = t.stat(items.length - failed.length, items.length, system, python.value);
  $("warnings").hidden = !skipped.length;
  $("warnings").replaceChildren();
  if (skipped.length) {
    verdict("unknown", t.partial(skipped.length), stat);
    $("warnings").append(el("p", t.limited));
    $("warnings").append(el("p", skipped[0]));
    if (skipped.length > 1) {
      const details = el("details");
      details.append(el("summary", t.partial(skipped.length)));
      for (const message of skipped.slice(1)) details.append(el("p", message));
      $("warnings").append(details);
    }
  } else if (missingData) verdict("unknown", t.unknown, t.unknownHelp);
  else if (failed.length) verdict("missing", t.missing(failed.length), stat);
  else verdict("ok", t.ready(items.length), stat);
  $("input-note").hidden = !extracted && !sample;
  $("input-note").textContent = extracted ? t.extracted : t.sample;
  $("results").hidden = false;
  $("filter").hidden = !failed.length || items.length === failed.length || items.length < 5;
  $("missing-only").onchange = () => matrix($("missing-only").checked ? failed : items);
  matrix(items);

  const compatible = pythons.map((_, i) => i).filter(i => items.every(item => check(item, i) === "yes"));
  compatible.sort((a, b) => Math.abs(column - a) - Math.abs(column - b) || b - a);
  $("switch").hidden = skipped.length > 0 || !failed.length || !compatible.length;
  if (!$("switch").hidden) {
    const best = compatible[0];
    $("switch-note").textContent = t.on(pythons[best]);
    $("change").textContent = t.move(pythons[best]);
    $("change").onclick = () => choose(best);
  }
  review(failed, !extracted && !skipped.length && items.every(item => item.pinned));
  const summary = [t.reportHeading, `PyPI · ${date} · ${system} · CPython ${python.value}.0`, ""];
  for (const item of items) {
    const query = item.name + (item.matches ? item.version : item.version ? "==" + item.version : "");
    let line = query + "  " + t[check(item, column)];
    if (item.matches && check(item, column) === "yes") line += " → " + matchingVersion(item, column);
    if (item.proposal) line += `  (${t.suggested} · ${item.name}==${item.proposal.version})`;
    summary.push(line);
  }
  if (skipped.length) summary.push("", t.limited, ...skipped);
  reportText = [...summary, "", t.caveat, t.details, ""].join("\n");
}

function download(name, text) {
  if (!text) return;
  const url = URL.createObjectURL(new Blob([text], {type: "text/plain;charset=utf-8"}));
  const link = el("a");
  link.href = url;
  link.download = name;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 30000);
}

// The textarea normalizes newlines. Preserve the file bytes in raw until the
// user edits the visible text. New input also invalidates pending file reads.
function setText(text, isSample = false) {
  reading++;
  sample = isSample;
  raw = text;
  input.value = text;
  render();
}

function showExample() {
  const rows = selection?.length ? selection : example.filter(pin => position(...pin.split("==")) >= 0);
  setText(rows.length ? rows.join("\n") : names[0], true);
}

function showLibrary() {
  const prefix = canonical($("search").value.trim());
  const found = names.filter(name => name.includes(prefix));
  found.sort((a, b) => Number(b.startsWith(prefix)) - Number(a.startsWith(prefix)));
  $("count").textContent = t.count(found.length);
  $("matches").replaceChildren();
  $("matches").scrollTop = 0;
  for (const name of found) {
    const version = projects[name].at(-1)[0];
    const button = el("button", name);
    button.append(el("span", version));
    button.onclick = () => {
      const separator = raw.includes("\r\n") ? "\r\n" : "\n";
      const beginning = !sample && raw ? raw + (raw.endsWith("\n") ? "" : separator) : "";
      setText(beginning + name + "==" + version);
      $("library").close();
      input.focus();
      input.scrollTop = input.scrollHeight;
    };
    $("matches").append(button);
  }
}

async function openFiles(files) {
  const id = ++reading;
  setTextWhileReading();
  let text;
  try {
    if (files.length !== 1) throw new Error();
    if (files[0].size > maxBytes) {
      fileProblem(t.big);
      return;
    }
    const decoder = new TextDecoder("utf-8", {fatal: true, ignoreBOM: true});
    text = decoder.decode(await files[0].arrayBuffer());
  } catch {
    if (id === reading) fileProblem(t.invalid);
    return;
  }
  if (id === reading) setText(text);
}

function setTextWhileReading() {
  $("file-error").hidden = true;
  $("results").hidden = true;
  $("filter").hidden = true;
  $("save").disabled = true;
  saveText = reportText = "";
  verdict("empty", t.busy, "");
}

function fileProblem(message) {
  $("file-error").textContent = message;
  $("file-error").hidden = false;
  verdict("error", t.error, message);
}

targets.forEach(key => platform.add(new Option(systems[key], key)));
pythons.forEach(py => python.add(new Option(py, py)));
python.value = "3.13";
platform.onchange = python.onchange = render;
for (const key of ["ja", "en"]) $(key).onclick = () => {
  lang = key;
  t = strings[lang];
  configure();
};
$("example").onclick = showExample;
$("clear").onclick = () => { setText(""); input.focus(); };
input.onfocus = () => { if (sample) input.select(); };
input.onpaste = event => {
  if (!event.clipboardData || !(sample || (input.selectionStart === 0 && input.selectionEnd === input.value.length))) return;
  event.preventDefault();
  setText(event.clipboardData.getData("text/plain"));
};
input.oninput = () => {
  reading++;
  sample = false;
  raw = input.value;
  render();
};
$("open").onclick = () => $("file").click();
$("file").onchange = () => {
  const files = Array.from($("file").files);
  $("file").value = "";
  if (files.length) openFiles(files);
};
document.ondragover = event => {
  if (event.dataTransfer.types.includes("Files")) {
    event.preventDefault();
    $("drop").classList.add("drag");
  }
};
document.ondragleave = () => $("drop").classList.remove("drag");
document.ondrop = event => {
  $("drop").classList.remove("drag");
  if (!event.dataTransfer.types.includes("Files")) return;
  event.preventDefault();
  openFiles(Array.from(event.dataTransfer.files));
};
$("save").onclick = () => {
  download("requirements.review.txt", saveText);
  $("saved").hidden = !saveText;
};
$("report").onclick = () => download("wheelaccord-summary.txt", reportText);
$("browse").onclick = () => {
  $("search").value = "";
  showLibrary();
  $("library").showModal();
};
$("close").onclick = () => $("library").close();
$("search").oninput = showLibrary;
configure();
showExample();
