"""Assemble the walkthrough from its dataset packages, its figure packages and its story.

Every figure arrives compiled, each from its own build step, with the
control parameters its dropdown and slider set.
"""

from __future__ import annotations

import inspect
from pathlib import Path

from common import DATASETS, dataset_package, figure_package, report_output, run_here
from signals import COMPONENT_FREQUENCIES_HZ, SYNTAX, lowpass_response, python_tokens

from limelight import (
    FigureViewAction,
    LimelightProject,
    PageGeometry,
    Typography,
    axes_action_add_axis_window_decorator,
    figure_view_action,
)


def main() -> None:
    run_here()
    project = LimelightProject(
        title="Signal filtering walkthrough",
        subtitle="Dropdown-controlled low-pass filter comparisons",
        description=(
            "A composite signal made from three sinusoids, filtered with several low-pass designs "
            "and cutoff frequencies."
        ),
        authors=["Limelight examples"],
        page=PageGeometry.paged(margin_lr_mm=10.0),
        document_version="0.1",
        typography=Typography(syntax=SYNTAX),
    )
    listing = inspect.getsource(lowpass_response)
    project.add_code_tokens("lowpass-response", python_tokens(listing))

    for dataset_id in DATASETS:
        project.add_dataset_package(dataset_package(dataset_id))
    for figure_id in ("signal-components", "filtered-output", "input-bode", "bode-response"):
        project.add_figure_package(figure_package(figure_id))

    def component_frequency_markers(figure_id: str) -> list[FigureViewAction]:
        # The same marker down both panels of a Bode plot: the magnitude
        # above and the phase below, so a component lines up across them.
        markers = []
        for frequency_hz in COMPONENT_FREQUENCIES_HZ:
            decorator = axes_action_add_axis_window_decorator(
                lower=frequency_hz,
                upper=frequency_hz,
                label=f"{frequency_hz:g} Hz",
            )
            markers.extend(
                figure_view_action(figure_id, decorator, panel=panel) for panel in (1, 2)
            )
        return markers

    project.set_story_markdown(
        f"""
# Signal Filtering

The input signal is a sum of three sinusoids:

$$
\\llrole{{variable symbol.x}}{{x}}(\\llrole{{parameter}}{{t}}) = \\sin(2\\pi 2\\llrole{{parameter}}{{t}}) + 0.55\\sin(2\\pi 13\\llrole{{parameter}}{{t}} + 0.35) + 0.28\\sin(2\\pi 45\\llrole{{parameter}}{{t}} + 0.8)
$$

The sampled signal uses an exact relative time basis: 400 Hz is represented as a 2500 microsecond step from `t = 0`, without inventing a wall-clock epoch.

The dropdown control selects a low-pass filter design and cutoff frequency. The selected value is a shared Limelight parameter, so the time-domain output and Bode plots stay synchronized.

## Input Signal

The composite input contains one low-frequency component, one mid-band component, and one high-frequency component. The slider control adjusts the opacity of the composite reference line (a `SliderCtrlSpec` bound to a float control parameter).

{project.story_figure("signal-components")}

## Filtered Output

A lower cutoff removes more of the 13 Hz and 45 Hz components. Bessel and critically damped filters trade sharper attenuation for smoother phase behavior.

{project.story_figure("filtered-output")}

## Bode Plots

The original signal has a discrete spectrum: energy at the three sinusoidal component frequencies. The filter Bode plots then show how the selected filter weights those frequencies in magnitude and phase.

@figure(input-bode-markers)

{project.story_figure("bode-response", actions=component_frequency_markers("bode-response"))}

## The Filters in Code

Each filter's response is a function of `frequencies_hz`{{role="parameter"}}, the frequencies relative to its cutoff. The listing's tokens come from Python's own `tokenize` module and travel beside the story, so the code stays as written; Limelight sets each in its style.

```python {{tokens=lowpass-response}}
{listing}```
""",
        base_dir=Path(".").resolve(),
    )
    print(project.write_archive(report_output(), overwrite=True))


if __name__ == "__main__":
    main()
