"""Figure: scheduled events, a row each on a discrete y-axis.

Its points are its own - no dataset package - so they are captured into the
figure package itself.
"""

from __future__ import annotations

from common import figure_package, run_here

from limelight import mpl_subplots

# The rows of the discrete y-axis, from the bottom up; "audit" never happens.
SCHEDULED_EVENTS = {"payment": range(0, 24), "interest": range(0, 24, 3), "review": [5, 17], "audit": []}


def main() -> None:
    run_here()
    # Each kind of event gets a row, in the order declared here - "audit"
    # included, though nothing happens on it - as matplotlib's own categorical
    # axis holds them.
    fig, ax = mpl_subplots()
    ax.yaxis.update_units(list(SCHEDULED_EVENTS))
    for event, months in SCHEDULED_EVENTS.items():
        if months:
            ax.plot([float(month) for month in months], [event] * len(months), linestyle="none", marker="x", label=event)
    ax.set_xlabel("Month")
    ax.set_ylabel("Event")
    ax.legend()
    fig.configure(
        id="discrete-event-axis",
        title="Scheduled events",
        caption=(
            "A discrete y-axis gives each event a row, in the order its categories are declared; "
            "a declared category nothing draws keeps its row. The lines draw their markers alone."
        ),
    )
    views = [fig.view(id="discrete-event-axis")]
    print(fig.write_pfig(figure_package("discrete-event-axis"), views=views, overwrite=True))


if __name__ == "__main__":
    main()
