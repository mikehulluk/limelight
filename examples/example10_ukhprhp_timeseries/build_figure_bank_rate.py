"""The Bank Rate as steps, with a dot at each recorded change."""

from __future__ import annotations

from common import dataset_package, figure_package

from limelight import mpl_subplots, read_dataset_package
from limelight.build import run_here


def main() -> None:
    run_here(__file__)
    steps = read_dataset_package(dataset_package("bank-rate-history-step"))
    changes = read_dataset_package(dataset_package("bank-rate-history"))
    # Dates on x, whole days, make a calendar-day axis.
    fig, ax = mpl_subplots(share_x="bank-rate-date", figsize=(8, 4))
    ax.plot(steps["date"], steps["rate"], label="Bank Rate")
    ax.scatter(changes["date"], changes["rate"], s=changes["dot-size"])
    ax.set_xlabel("Date")
    ax.set_ylabel("Bank Rate (%)")
    ax.legend()
    fig.configure(
        id="bank-rate-history",
        title="Historic Bank of England interest rate",
        caption=(
            "Bank of England Bank Rate changes from the source CSV. The line is expanded "
            "into steps and dots mark the recorded change dates."
        ),
    )
    print(fig.write_pfig(figure_package("bank-rate-history"), overwrite=True))


if __name__ == "__main__":
    main()
