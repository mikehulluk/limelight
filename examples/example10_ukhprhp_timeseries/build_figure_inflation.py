"""Private rent and house price annual inflation, a month at a time."""

from __future__ import annotations

from common import dataset_path

from limelight import mpl_subplots, read_dataset
from limelight.build import step


def main() -> None:
    out = step(__file__)
    package = read_dataset(dataset_path("uk-house-price-rent-inflation"))
    # The month-start dates as months: a monthly calendar axis.
    months = package["date"].astype("datetime64[M]")
    fig, ax = mpl_subplots(x_group="calendar-month", figsize=(8, 4))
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
    print(fig.write_figo(out))


if __name__ == "__main__":
    main()
