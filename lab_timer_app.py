# Lab Timer dashboard (Shiny for Python): PCR thermocycler / incubation countdown in the browser.
# Python port of lab_timer_app.R; same protocols, schedule logic and dashboard.
# Run:        shiny run --launch-browser lab_timer_app.py
# Self-check: python lab_timer_app.py

import time

import numpy as np
from matplotlib.figure import Figure
from shiny import App, reactive, render, req, ui

# Protocols: one entry per step. cycles > 1 repeats the whole "cycle" block.
PROTOCOLS = {
    "pcr": [
        dict(name="Initial denaturation", temp=95, sec=180, block="init"),
        dict(name="Denaturation",         temp=95, sec=30,  block="cycle"),
        dict(name="Annealing",            temp=55, sec=30,  block="cycle"),
        dict(name="Extension",            temp=72, sec=60,  block="cycle"),
        dict(name="Final extension",      temp=72, sec=300, block="final"),
        dict(name="Hold",                 temp=4,  sec=60,  block="hold"),
    ],
    "incubation": [
        dict(name="Incubate 37 C", temp=37, sec=3600, block="init"),
    ],
}


def build_schedule(steps, cycles):
    """Expand a protocol into a flat list of steps with start/end times and cycle numbers."""
    pre = [dict(s, cycle=0) for s in steps if s["block"] == "init"]
    cyc = [dict(s, cycle=i) for i in range(1, cycles + 1) for s in steps if s["block"] == "cycle"]
    post = [dict(s, cycle=0) for s in steps if s["block"] in ("final", "hold")]
    sched, t = pre + cyc + post, 0
    for s in sched:
        s["start"], t = t, t + s["sec"]
        s["end"] = t
    return sched


def current_step(s, elapsed):
    """Index of the step active at `elapsed` seconds (last step once finished)."""
    return next((i for i, st in enumerate(s) if elapsed < st["end"]), len(s) - 1)


def fmt_mmss(x):
    x = int(x)
    return f"{x // 60:02d}:{x % 60:02d}"


def temp_col(t):
    """Blue (cold) to red (hot) by temperature."""
    f = min(max((t - 4) / (95 - 4), 0), 1)
    return (f, 0.2, 1 - f)


def draw_timer(s, elapsed, title):
    total = s[-1]["end"]
    done = elapsed >= total
    st = s[current_step(s, elapsed)]
    left = 0 if done else st["end"] - elapsed
    frac = 1 if done else (elapsed - st["start"]) / st["sec"]
    ncyc = max(x["cycle"] for x in s)
    col = temp_col(st["temp"])

    fig = Figure(figsize=(7, 7))
    ax = fig.add_subplot()
    ax.set_xlim(-1.2, 1.2)
    ax.set_ylim(-1.5, 1.3)
    ax.set_aspect("equal")
    ax.axis("off")

    # countdown ring: grey track + coloured arc of elapsed step fraction
    th = np.linspace(0, 2 * np.pi, 300)
    ax.plot(np.cos(th), np.sin(th), color="0.85", lw=10)
    if frac > 0:
        arc = np.linspace(np.pi / 2, np.pi / 2 - 2 * np.pi * frac, 300)
        ax.plot(np.cos(arc), np.sin(arc), color=col, lw=10)

    ax.text(0, 0.30, "DONE" if done else st["name"], ha="center", va="center", fontsize=16, weight="bold")
    ax.text(0, 0.00, fmt_mmss(left), ha="center", va="center", fontsize=36, weight="bold")
    ax.text(0, -0.30, f"{st['temp']} C", ha="center", va="center", fontsize=20, color=col)
    if ncyc > 0 and st["cycle"] > 0:
        ax.text(0, -0.55, f"cycle {st['cycle']} / {ncyc}", ha="center", va="center", fontsize=13)

    # timeline bar: each step coloured by temperature, marker = now
    x0, x1, y0, y1 = -1.1, 1.1, -1.15, -1.0
    w = x1 - x0
    ax.broken_barh([(x0 + w * x["start"] / total, w * x["sec"] / total) for x in s], (y0, y1 - y0),
                   facecolors=[temp_col(x["temp"]) for x in s])
    xn = x0 + w * min(elapsed, total) / total
    ax.plot([xn, xn], [y0 - 0.05, y1 + 0.05], color="black", lw=3)
    ax.text(0, -1.3, f"elapsed {fmt_mmss(min(elapsed, total))}   remaining {fmt_mmss(max(total - elapsed, 0))}",
            ha="center", va="center", fontsize=11)
    ax.set_title(title, fontsize=16, weight="bold")
    return fig


BEEP_JS = """
Shiny.addCustomMessageHandler('beep', function(n) {
  var ctx = new (window.AudioContext || window.webkitAudioContext)();
  for (var k = 0; k < n; k++) {
    var o = ctx.createOscillator(); o.frequency.value = 880; o.connect(ctx.destination);
    o.start(ctx.currentTime + k * 0.3); o.stop(ctx.currentTime + k * 0.3 + 0.15);
  }
});"""

app_ui = ui.page_fluid(
    ui.head_content(ui.tags.script(ui.HTML(BEEP_JS))),
    ui.panel_title("Lab Timer"),
    ui.layout_sidebar(
        ui.sidebar(
            ui.input_select("protocol", "Protocol", {"pcr": "PCR", "incubation": "Incubation (37 C, 60 min)"}),
            ui.panel_conditional("input.protocol == 'pcr'",
                                 ui.input_numeric("cycles", "PCR cycles", 30, min=1, max=60)),
            ui.input_numeric("speed", "Speed (1 = real time)", 1, min=1, max=3600),
            ui.input_action_button("start", "Start / Pause", class_="btn-primary"),
            ui.input_action_button("reset", "Reset"),
            ui.tags.p(ui.tags.small("Beeps at each step change. Browser may need one click first to allow sound.")),
            width=300,
        ),
        ui.output_plot("dash", height="560px"),
    ),
)


def server(input, output, session):
    running = reactive.value(False)
    acc = reactive.value(0.0)  # real seconds accumulated before the current run segment
    t0 = reactive.value(0.0)
    last_step = reactive.value(-1)

    def speed():
        return min(3600, max(1, req(input.speed())))  # UI min/max are client-side only

    @reactive.calc
    def schedule():
        protocol = input.protocol()
        req(protocol in PROTOCOLS)
        cycles = min(60, max(1, int(req(input.cycles())))) if protocol == "pcr" else 1
        return build_schedule(PROTOCOLS[protocol], cycles)

    @reactive.effect
    @reactive.event(input.protocol, input.cycles, input.speed, input.reset, ignore_init=True)
    def _reset():
        running.set(False); acc.set(0.0); last_step.set(-1)

    @reactive.effect
    @reactive.event(input.start)
    def _start_pause():
        if running():
            acc.set(acc() + time.monotonic() - t0()); running.set(False)
        else:
            t0.set(time.monotonic()); running.set(True)

    @reactive.calc
    def elapsed():
        if running():
            reactive.invalidate_later(0.25)
        real = acc() + (time.monotonic() - t0() if running() else 0)
        return real * speed()

    @reactive.effect
    async def _beep():  # beep on step change / completion
        e = elapsed()
        with reactive.isolate():
            s, is_running, last, spd = schedule(), running(), last_step(), speed()
        if not is_running:
            return
        i = current_step(s, e)
        if i != last:
            if last != -1:
                await session.send_custom_message("beep", 1)
            last_step.set(i)
        total = s[-1]["end"]
        if e >= total:
            await session.send_custom_message("beep", 3)
            acc.set(total / spd)
            running.set(False)

    @render.plot
    def dash():
        return draw_timer(schedule(), elapsed(), input.protocol().upper())


app = App(app_ui, server)


if __name__ == "__main__":  # self-check of the schedule arithmetic and drawing
    s = build_schedule(PROTOCOLS["pcr"], 30)
    assert len(s) == 1 + 30 * 3 + 2
    assert s[-1]["end"] == 180 + 30 * 120 + 300 + 60 == 4140
    assert all(a["end"] == b["start"] for a, b in zip(s, s[1:]))
    assert current_step(s, 0) == 0 and current_step(s, 179.9) == 0
    assert s[current_step(s, 180)]["name"] == "Denaturation" and s[current_step(s, 180)]["cycle"] == 1
    assert s[current_step(s, 180 + 120 * 29 + 60)]["name"] == "Extension"
    assert s[current_step(s, 180 + 120 * 29 + 60)]["cycle"] == 30
    assert current_step(s, 4140) == current_step(s, 10**6) == len(s) - 1
    inc = build_schedule(PROTOCOLS["incubation"], 1)
    assert len(inc) == 1 and inc[-1]["end"] == 3600
    assert fmt_mmss(0) == "00:00" and fmt_mmss(125.9) == "02:05"
    assert temp_col(4) == (0, 0.2, 1) and temp_col(95) == (1, 0.2, 0)
    for e in (0, 200, 4140, 5000):
        draw_timer(s, e, "PCR")
    draw_timer(inc, 1800, "INCUBATION")
    print("self-check passed")
