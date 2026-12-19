"""Figure: the photograph, drawn with imshow.

The picture is read from its dataset (`ss.Array2D.image` reads the PNG with
Pillow) and drawn as matplotlib draws any 2-D array: `imshow` puts row 0 at
the top, so the figure's y axis runs downwards, as it does here. Capture
writes the array into a recording of the figure's own, which the figure
package holds, and the colour bar comes with its label.
"""

from __future__ import annotations

from common import PHOTO_DATASET, PHOTO_PACKAGE

from limelight import mpl_subplots, read_dataset
from limelight.build import run_here


def main() -> None:
    run_here(__file__)
    photo = read_dataset(PHOTO_DATASET)
    with photo.spec.open() as recording:
        pixels = recording.images["photo"].read()
    fig, ax = mpl_subplots(figsize=(6.0, 4.0))
    image = ax.imshow(pixels, cmap="gray", vmin=0, vmax=255, interpolation="nearest", name="photo")
    fig.colorbar(image, ax=ax, label="Brightness")
    ax.set_xlabel("Column (pixels)")
    ax.set_ylabel("Row (pixels)")
    fig.configure(
        id="photo",
        title="A photograph",
        caption="A greyscale PNG drawn with imshow: row 0 at the top, one cell a pixel.",
    )
    print(fig.write_pfig(PHOTO_PACKAGE, overwrite=True))


if __name__ == "__main__":
    main()
