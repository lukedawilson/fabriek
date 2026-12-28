/* Landing page motion: sections reveal as they scroll in, and the example run
   plays through the YAML beside it. Everything is complete without this file,
   and nothing plays by itself when the visitor prefers reduced motion. */
(() => {
  const home = document.querySelector(".fabriek-home");
  if (!home || !("IntersectionObserver" in window)) return;
  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)");

  /* Reveal: only elements still below the fold are hidden first, so nothing
     already on screen flashes. */
  const revealer = new IntersectionObserver((entries) => {
    for (const entry of entries) {
      if (!entry.isIntersecting) continue;
      entry.target.classList.add("home-revealed");
      revealer.unobserve(entry.target);
    }
  }, { rootMargin: "0px 0px -8% 0px" });
  if (!reduced.matches) {
    const targets = home.querySelectorAll(
      ".home-section .home-split-copy, .home-section .home-screenshot, " +
      ".home-section .home-command-panel, .home-feature-card, .home-manual-card"
    );
    for (const target of targets) {
      if (target.getBoundingClientRect().top < window.innerHeight) continue;
      const column = [...target.parentElement.children].indexOf(target) % 3;
      target.style.setProperty("--home-reveal-delay", `${column * 80}ms`);
      target.classList.add("home-reveal");
      revealer.observe(target);
    }
  }

  /* Example run */
  const loop = home.querySelector(".home-loop");
  const body = loop?.querySelector(".home-command-body");
  const code = body?.querySelector("pre code");
  const button = loop?.querySelector(".home-run-control");
  if (!code || !button) return;

  const nodes = Object.fromEntries(
    [...loop.querySelectorAll("[data-node]")].map((el) => [el.dataset.node, el])
  );
  const cards = [...loop.querySelectorAll("[data-step]")];
  const back = loop.querySelector(".home-run-back");
  const attempt = loop.querySelector(".home-run-attempt");
  const lines = code.textContent.replace(/\n$/, "").split("\n");
  const band = document.createElement("div");
  band.className = "home-code-band";
  body.append(band);

  const block = (name) => {
    const first = lines.findIndex((line) => line.trim() === `- name: ${name}`);
    let last = first;
    while (last + 1 < lines.length && lines[last + 1].trim()) last += 1;
    return [first, last];
  };
  const ranges = {
    dev: block("dev"),
    test: block("test"),
    commit: block("commit"),
  };
  const failLine = lines.findIndex((line) => line.trim().startsWith("on_fail:"));
  ranges.fail = [failLine, failLine];

  /* Position of a line's own text. The code box can't be divided evenly into
     lines, because its border and scrollbar add to its height. */
  const lineBox = (index) => {
    const text = lines[index];
    let offset =
      lines.slice(0, index).join("\n").length + (index ? 1 : 0) +
      text.length - text.trimStart().length;
    const walker = document.createTreeWalker(code, NodeFilter.SHOW_TEXT);
    let node = walker.nextNode();
    while (node && offset >= node.length) {
      offset -= node.length;
      node = walker.nextNode();
    }
    const range = document.createRange();
    range.setStart(node, offset);
    range.setEnd(node, offset + 1);
    return range.getBoundingClientRect();
  };

  let shown = null;
  const highlight = (name) => {
    shown = name;
    band.classList.toggle("home-code-band-on", Boolean(name));
    band.classList.toggle("home-code-band-fail", name === "fail");
    if (!name) return;
    const [first, last] = ranges[name];
    const top = lineBox(first).top - body.getBoundingClientRect().top - 2;
    const height = lineBox(last).bottom - lineBox(first).top + 4;
    band.style.transform = `translateY(${top}px)`;
    band.style.height = `${height}px`;
  };
  const activate = (step) => {
    for (const card of cards) {
      card.classList.toggle("home-loop-step-on", card.dataset.step === step);
    }
  };
  const setNode = (name, state) => {
    nodes[name].dataset.state = state;
    nodes[name].querySelector(".home-run-state").textContent = state;
  };

  const frames = [
    { dev: "running", test: "pending", commit: "pending", on: "dev", n: 1 },
    { dev: "pass", test: "running", commit: "pending", on: "test", n: 1 },
    { dev: "pass", test: "fail", commit: "pending", on: "test", line: "fail", n: 1 },
    { dev: "running", test: "pending", commit: "pending", on: "dev", n: 2 },
    { dev: "pass", test: "running", commit: "pending", on: "test", n: 2 },
    { dev: "pass", test: "pass", commit: "running", on: "commit", n: 2 },
    { dev: "pass", test: "pass", commit: "pass", on: null, n: 2 },
  ];
  let index = frames.length - 1;
  let timer = null;

  const show = () => {
    const frame = frames[index];
    for (const name of Object.keys(nodes)) setNode(name, frame[name]);
    back.classList.toggle("home-run-back-on", frame.line === "fail");
    attempt.textContent = `Attempt ${frame.n}`;
    activate(frame.on);
    highlight(frame.line || frame.on);
  };
  const label = () => {
    const done = index === frames.length - 1;
    button.textContent = timer ? "Pause" : done ? "Replay" : "Resume";
  };
  const tick = () => {
    index += 1;
    show();
    timer = index < frames.length - 1 ? setTimeout(tick, 1300) : null;
    label();
  };
  const play = () => {
    if (index === frames.length - 1) index = -1;
    tick();
  };
  const pause = () => {
    clearTimeout(timer);
    timer = null;
    label();
  };

  button.hidden = false;
  button.addEventListener("click", () => (timer ? pause() : play()));
  for (const card of cards) {
    card.addEventListener("pointerenter", () => {
      if (timer) return;
      activate(card.dataset.step);
      highlight(card.dataset.step);
    });
    card.addEventListener("pointerleave", () => {
      if (!timer) show();
    });
  }
  window.addEventListener("resize", () => highlight(shown));

  if (!reduced.matches) {
    const starter = new IntersectionObserver((entries) => {
      if (!entries.some((entry) => entry.isIntersecting)) return;
      starter.disconnect();
      play();
    }, { threshold: 0.6 });
    starter.observe(loop.querySelector(".home-run"));
  }
})();
