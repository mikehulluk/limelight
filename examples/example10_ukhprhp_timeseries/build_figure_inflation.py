"""Private rent and house price annual inflation, a month at a time."""

from __future__ import annotations

from common import dataset_package, figure_package

from limelight import mpl_subplots, read_dataset_package
from limelight.build import run_here


def main() -> None:
    run_here(__file__)
    package = read_dataset_package(dataset_package("uk-house-price-rent-inflation"))
    # The month-start dates as months: a monthly calendar axis.
    months = package["date"].astype("datetime64[M]")
    fig, ax = mpl_subplots(share_x="calendar-month", figsize=(8, 4))
    ax.plot(months, package["pipr"], label="PIPR")
    ax.plot(months, package["uk-hpi"], label="UK HPI")
    ax.set_xlabel("Month")
    ax.set_ylabel("Annual inflation (%)")
    ax.legend()
    fig.configure(
        id="inflation-timeseries",
        title="Private rent and house price annual inflation",
        caption=(
            "Monthly annual inflation rates from the ONS Figure 1 CSV. The final UK HPI "
            "observation is blank in the source and is stored as null."
        ),
    )
    print(fig.write_pfig(figure_package("inflation-timeseries"), overwrite=True))


if __name__ == "__main__":
    main()
