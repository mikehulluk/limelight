"""Figure: depth against temperature, each point coloured by its temperature and sized by its sample volume."""

from __future__ import annotations

from common import dataset_package, figure_package, run_here

from limelight import mpl_subplots, read_dataset_package


def main() -> None:
    run_here()
    measurements = read_dataset_package(dataset_package("depth-measurements"))
    temperature = measurements["temperature-c"]
    fig, ax = mpl_subplots()
    points = ax.scatter(
        measurements["depth-m"], temperature, c=temperature, s=measurements["sample-volume-ml"], label="Measurements"
    )
    fig.colorbar(points, ax=ax, label="temperature-c")
    ax.set_xlabel("Depth (m)")
    ax.set_ylabel("Temperature (C)")
    ax.legend()
    fig.configure(
        id="continuous-color-by",
        title="Continuous colorBy with size legend",
        caption=(
            "Each point's color encodes temperature on a continuous colormap (with a colorbar), "
            "and its size encodes sample volume (with a size legend)."
        ),
    )
    views = [fig.view(id="continuous-color-by")]
    print(fig.write_pfig(figure_package("continuous-color-by"), views=views, overwrite=True))


if __name__ == "__main__":
    main()
