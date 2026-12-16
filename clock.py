# Dynamic analog clock (matplotlib). Python port of clock.R.
# Run: python clock.py   (close the window or press Ctrl+C to stop)

from datetime import datetime

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.animation import FuncAnimation


def draw_clock(ax, t):
    h, m, s = t.hour % 12, t.minute, t.second
    hour_angle = np.pi / 2 - 2 * np.pi * (h + m / 60) / 12
    minute_angle = np.pi / 2 - 2 * np.pi * (m + s / 60) / 60
    second_angle = np.pi / 2 - 2 * np.pi * s / 60

    ax.clear()
    ax.set_xlim(-1.2, 1.2)
    ax.set_ylim(-1.2, 1.2)
    ax.set_aspect("equal")
    ax.axis("off")

    th = np.linspace(0, 2 * np.pi, 300)
    ax.plot(np.cos(th), np.sin(th), color="black", lw=2)
    for n in range(1, 13):
        a = np.pi / 2 - 2 * np.pi * n / 12
        ax.text(0.82 * np.cos(a), 0.82 * np.sin(a), str(n), ha="center", va="center")
    for angle, length, col, lw in ((hour_angle, 0.50, "black", 6),
                                   (minute_angle, 0.75, "blue", 4),
                                   (second_angle, 0.90, "red", 2)):
        ax.plot([0, length * np.cos(angle)], [0, length * np.sin(angle)], color=col, lw=lw)
    ax.plot(0, 0, "ko", markersize=8)
    ax.set_title(t.strftime("%H:%M:%S"))


if __name__ == "__main__":
    fig, ax = plt.subplots(figsize=(6, 6))
    anim = FuncAnimation(fig, lambda _: draw_clock(ax, datetime.now()),
                         interval=100, cache_frame_data=False)  # 10 updates per second
    try:
        plt.show()
    except KeyboardInterrupt:
        print("\nClock stopped.")
