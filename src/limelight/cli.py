from __future__ import annotations

import argparse
import hashlib
import json
import logging
import sys
from pathlib import Path
from typing import Any, Sequence
from urllib.parse import urlsplit

import seriessource as ss

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from limelight.app import LimelightRuntime
    from limelight.logging_config import configure_logging
    from limelight.metadata import metadata_entries
    from limelight.reader import LimelightError, LimelightPackage, open_limelight
    from limelight.typography import verify_fonts
    from limelight.story_syntax import verify_code_tokens
    from limelight.story_markdown import unknown_story_figure_views
    from limelight.semantic import validate_manifest_semantics
    from limelight.settings import load_settings
else:
    from .app import LimelightRuntime
    from .logging_config import configure_logging
    from .metadata import metadata_entries
    from .reader import LimelightError, LimelightPackage, open_limelight
    from .typography import verify_fonts
    from .story_syntax import verify_code_tokens
    from .story_markdown import unknown_story_figure_views
    from .semantic import validate_manifest_semantics
    from .settings import load_settings
    from .signing import verify_manifest_signatures

logger = logging.getLogger("limelight.cli")

# The subcommands, in the order they are shown. `LL` uses these to tell a
# request for the CLI from a package to open in the app.
COMMANDS = ("json", "summary", "verify", "pdf", "meta", "bundle", "login", "logout", "desktop-entry")


_ALLOW_DOWNLOADS_HELP = (
    "Download the url files a package's datasets name from hosts not yet Allowed in Settings. "
    "Hosts Blocked in Settings are refused even with this. A sign-in made with `LL login` is used."
)


def _download(specs: Sequence[Any], allow_all: bool) -> None:
    """What the CLI does before reading a package's datasets: downloads each
    `url` file not downloaded yet from a host Allowed in Settings (or, with
    --allow-downloads, any host not Blocked), with progress on stderr. What
    it reads after is read with downloads off: a file left behind is
    UNCHECKED (verify) or a figure that cannot be drawn (pdf). A download
    that fails is an error."""
    from seriessource.fetching import is_downloaded

    decisions = ss.downloads.decisions()
    for spec in specs:
        for url in spec.urls():
            host = urlsplit(url.url).hostname or ""
            if is_downloaded(url) or decisions.get(host) == "block":
                continue
            if not (allow_all or decisions.get(host) == "allow"):
                continue
            print(f"Downloading {url.url} ({url.size_bytes:,} bytes)", file=sys.stderr)
            last = [-1]

            def progress(_url: str, done: int, total: int) -> None:
                tenth = 10 * done // max(total, 1)
                if tenth != last[0]:
                    last[0] = tenth
                    print(f"  {10 * tenth}% of {url.url}", file=sys.stderr)

            def waiting(_url: str, seconds: float, attempt: int, host: str = host) -> None:
                print(f"  {host} is busy; trying again in {seconds:.0f} s (try {attempt + 1})", file=sys.stderr)

            try:
                ss.fetch(url, progress=progress, on_wait=waiting)
            except ss.NeedsSignIn as need:
                raise LimelightError(f"{need}; run: LL login {url.url}") from None
            except ss.Error as error:
                raise LimelightError(str(error)) from None


def _run_login(url: str) -> int:
    from seriessource import signin

    store = signin.store()
    if not store.keychain_available():
        print("login: there is no keychain on this computer, so there is nowhere safe to keep a sign-in", file=sys.stderr)
        return 1
    try:
        plan = signin.discover(url, None)
        device = signin.start(plan)
        print(f"Sign in to {plan.host} at {device.verification_uri}", file=sys.stderr)
        print(f"and type this code: {device.user_code}", file=sys.stderr)
        print("Only type it on that site. Waiting for you to approve...", file=sys.stderr)
        token = signin.poll(device)
    except KeyboardInterrupt:
        print("login: cancelled", file=sys.stderr)
        return 1
    except ss.SignInError as error:
        print(f"login: {error}", file=sys.stderr)
        return 1
    if not store.put(token, remember=True):
        print("login: the keychain would not keep the sign-in", file=sys.stderr)
        return 1
    who = f" as {token.account}" if token.account else ""
    print(f"Signed in{who} for {plan.resource}", file=sys.stderr)
    return 0


def _run_logout(resource: str) -> int:
    from seriessource import signin

    store = signin.store()
    try:
        signed_out = store.sign_out(resource)
    except ss.SignInError as error:
        print(f"logout: {error}", file=sys.stderr)
        return 1
    if not signed_out:
        known = ", ".join(token.resource for token in store.sign_ins()) or "none"
        print(f"logout: no sign-in for {resource} (signed in: {known})", file=sys.stderr)
        return 1
    print(f"Signed out of {resource}", file=sys.stderr)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    settings = load_settings()
    pdf_settings = settings.get("pdf", {})
    default_rolling_build = bool(pdf_settings.get("rollingBuild", False))
    from .pdf_export import DEFAULT_RASTER_DPI, DEFAULT_RASTERIZE_ABOVE_POINTS

    parser = argparse.ArgumentParser(
        prog="limelight-cli",
        description="Inspect and validate Limelight packages without opening the app.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    json_parser = subparsers.add_parser("json", help="Print the normalized project manifest as JSON")
    json_parser.add_argument("package", help="Path to a .limelight or .ll folder or archive")

    summary_parser = subparsers.add_parser("summary", help="Print a project summary")
    summary_parser.add_argument("package", help="Path to a .limelight or .ll folder or archive")

    verify_parser = subparsers.add_parser("verify", help="Validate one or more Limelight packages")
    verify_parser.add_argument("packages", nargs="+", help="Paths to .limelight or .ll folders or archives")
    verify_parser.add_argument("--allow-downloads", action="store_true", help=_ALLOW_DOWNLOADS_HELP)

    pdf_parser = subparsers.add_parser("pdf", help="Render each package's story document to a PDF")
    pdf_parser.add_argument("packages", nargs="+", help="Paths to .limelight or .ll folders or archives")
    pdf_parser.add_argument("--allow-downloads", action="store_true", help=_ALLOW_DOWNLOADS_HELP)
    pdf_parser.add_argument(
        "--rasterize-above",
        type=_rasterize_threshold,
        default=None,
        metavar="POINTS",
        help=(
            "Draw a figure's lines, scatters and bands as images when one has more than POINTS "
            "points, keeping axes and text vector; 'never' keeps every figure vector. Defaults to "
            "the pdf block's rasterizeAbovePoints in limelight-setting.json, else "
            f"{DEFAULT_RASTERIZE_ABOVE_POINTS}."
        ),
    )
    pdf_parser.add_argument(
        "--raster-dpi",
        type=int,
        default=None,
        metavar="DPI",
        help=(
            "Resolution of the rasterised artists. Defaults to the pdf block's rasterDpi in "
            f"limelight-setting.json, else {DEFAULT_RASTER_DPI}."
        ),
    )
    pdf_parser.add_argument(
        "--rolling-build",
        action="store_true",
        default=default_rolling_build,
        help=(
            "Name output as <name>-<documentVersion>-<sha8>.pdf and maintain a <name>.pdf symlink "
            "pointing at it, instead of the default <input>.pdf. "
            f"Defaults to {default_rolling_build} (from limelight-setting.json if present)."
        ),
    )

    meta_parser = subparsers.add_parser(
        "meta",
        help="Print a package's metadata as a JSON list of {name, type, value}, values typed",
    )
    meta_parser.add_argument("package", help="Path to a .limelight or .ll folder or archive")

    bundle_parser = subparsers.add_parser(
        "bundle",
        help="Make a .llf package folder self-contained: copy the data files its datasets name outside it in, and zip it",
    )
    bundle_parser.add_argument("package", help="Path to a .llf folder")
    bundle_parser.add_argument(
        "--out",
        help="Where to write: a .llf folder, or a .limelight/.ll zip (default: the folder's name as a .limelight zip)",
    )
    bundle_parser.add_argument("--overwrite", action="store_true", help="Replace the output if it exists")

    login_parser = subparsers.add_parser(
        "login",
        help="Sign in to a site that holds a package's data, keeping the sign-in in the keychain",
    )
    login_parser.add_argument("url", help="An https URL of the data (or of the site's API) to sign in for")

    logout_parser = subparsers.add_parser("logout", help="Sign out: revoke and forget a stored sign-in")
    logout_parser.add_argument("resource", help="The resource signed in to, as `LL login` printed it")

    desktop_parser = subparsers.add_parser(
        "desktop-entry",
        help="Install a Linux desktop entry for this install, so the app has a taskbar icon and owns .limelight and .ll files",
    )
    desktop_parser.add_argument("--remove", action="store_true", help="Remove the entry instead")

    compare_parser = subparsers.add_parser(
        "mpl-compare",
        help="Draw a matplotlib script's figures plainly and through Limelight, and compare them",
        description=(
            "Runs SCRIPT twice: as it is, saving each figure it makes, and under mpl_capture.capture(), "
            "drawing each captured figure as Limelight does. Writes both PNGs, a difference image and a "
            "side-by-side per figure, and report.md, to --out."
        ),
    )
    compare_parser.add_argument("script", help="A Python script that draws with matplotlib")
    compare_parser.add_argument("--out", help="Output folder (default: <script>-compare next to the script)")
    compare_parser.add_argument("--dpi", type=float, default=100.0, help="Pixels per inch for both renders (default 100)")
    compare_parser.add_argument(
        "--threshold", type=float, default=None, help="How far (0..1) a pixel may differ before it counts (default 0.1)"
    )

    args = parser.parse_args(argv)
    log_path = configure_logging()
    logger.info("Limelight CLI started with log file %s", log_path)

    if args.command == "desktop-entry":
        return _run_desktop_entry(remove=args.remove)
    if args.command == "login":
        return _run_login(args.url)
    if args.command == "logout":
        return _run_logout(args.resource)
    if args.command == "mpl-compare":
        return _run_mpl_compare(args.script, args.out, dpi=args.dpi, threshold=args.threshold)
    if args.command == "bundle":
        return _run_bundle(args.package, args.out, overwrite=args.overwrite)
    if args.command == "verify":
        return _run_verify(args.packages, allow_downloads=args.allow_downloads)
    if args.command == "pdf":
        try:
            figure_options = _figure_pdf_options(pdf_settings, args.rasterize_above, args.raster_dpi)
        except (TypeError, ValueError) as error:
            pdf_parser.error(str(error))
        return _run_pdf(
            args.packages,
            rolling_build=args.rolling_build,
            figure_options=figure_options,
            allow_downloads=args.allow_downloads,
        )

    try:
        with open_limelight(args.package) as package:
            logger.info("Reading Limelight package %s", package.path)
            manifest = package.manifest_json()
            validate_manifest_semantics(manifest, package.datasets(manifest))
            if args.command == "json":
                print(json.dumps(manifest, indent=2))
            elif args.command == "meta":
                print(json.dumps(metadata_entries(manifest), indent=2))
            else:
                print(_summarize(package, manifest))
    except (FileNotFoundError, LimelightError, ss.Error) as error:
        logger.exception("Limelight failed: %s", error)
        print(f"error: {error}", file=sys.stderr)
        return 1
    except Exception:
        logger.exception("Unexpected Limelight failure")
        return 1

    return 0


def _run_mpl_compare(script: str, out: str | None, *, dpi: float, threshold: float | None) -> int:
    from . import mpl_compare

    script_path = Path(script)
    out_dir = Path(out) if out is not None else script_path.with_name(f"{script_path.stem}-compare")
    try:
        results = mpl_compare.compare(
            script_path, out_dir, dpi=dpi, threshold=mpl_compare.DEFAULT_THRESHOLD if threshold is None else threshold
        )
    except (FileNotFoundError, ValueError, LimelightError, ss.Error) as error:
        print(f"mpl-compare: {error}", file=sys.stderr)
        return 1
    for result in results:
        print(f"{result.figure_id}: {result.mismatch:.1%} of pixels differ  ({result.side_by_side_png})")
    warnings_count = len(results[0].warnings) if results else 0
    print(f"{warnings_count} capture warning(s); see {out_dir / 'report.md'}")
    return 0


def _run_desktop_entry(*, remove: bool) -> int:
    from . import desktop_entry

    try:
        paths = desktop_entry.remove() if remove else desktop_entry.install()
    except (RuntimeError, FileNotFoundError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    verb = "Removed" if remove else "Wrote"
    for path in paths:
        print(f"{verb} {path}")
    if not remove:
        print("Limelight now appears in the applications menu, and .limelight and .ll files open with it.")
    elif not paths:
        print("No desktop entry was installed.")
    return 0


def _summarize(package: LimelightPackage, manifest: dict[str, Any]) -> str:
    project = manifest["project"]
    story = manifest["story"]
    datasets = manifest["datasets"]
    figure_specs = manifest["figures"]
    figure_views = manifest["figureViews"]

    lines = [
        f"Package: {package.path}",
        f"Project: {project['title']}",
        f"Datasets: {len(datasets)}",
        f"Figure specs: {len(figure_specs)}",
        f"Figure views: {len(figure_views)}",
        f"Story: {story['documentPath']} ({story['format']})",
    ]

    metadata = metadata_entries(manifest)
    if metadata:
        lines.append("")
        lines.append("Metadata:")
        lines.extend(f"- {entry['name']} ({entry['type']}): {entry['value']}" for entry in metadata)

    if figure_specs:
        lines.append("")
        lines.append("Figure specs:")
        lines.extend(
            f"- Figure spec {index}. {figure_spec['id']}: {figure_spec['title']}"
            for index, figure_spec in enumerate(figure_specs, start=1)
        )

    return "\n".join(lines)


def _run_bundle(package: str, out: str | None, *, overwrite: bool) -> int:
    from .bundle import bundle

    try:
        target = bundle(package, out, overwrite=overwrite)
    except (FileExistsError, FileNotFoundError, LimelightError, ss.Error) as error:
        print(f"bundle: {error}", file=sys.stderr)
        return 1
    print(f"Wrote {target}")
    return 0


def _run_verify(paths: Sequence[str], *, allow_downloads: bool = False) -> int:
    from .semantic import verify_datasets

    ss.downloads("never")
    failed = False
    for raw_path in paths:
        try:
            with open_limelight(raw_path) as package:
                manifest = package.manifest_json()
                datasets = package.datasets(manifest)
                validate_manifest_semantics(manifest, datasets)
                _download(list(datasets.values()), allow_downloads)
                unchecked = verify_datasets(datasets)
                verify_fonts(package, manifest)
                verify_code_tokens(package, manifest)
                _verify_story_figure_views(package, manifest)
                signature_checks = verify_manifest_signatures(package, manifest, datasets)
            for line in unchecked:
                print(f"UNCHECKED {line}")
            for line in _signature_check_lines(signature_checks):
                print(line)
                if line.startswith("INVALID"):
                    failed = True
            print(f"OK {raw_path}")
        except (FileNotFoundError, LimelightError, ss.Error) as error:
            print(f"INVALID {raw_path}: {error}")
            failed = True
    return 1 if failed else 0


def _verify_story_figure_views(package: Any, manifest: dict[str, Any]) -> None:
    """Every `@figure(...)` in the story names a figure view the package has."""

    story_path = manifest["story"]["documentPath"]
    problem = unknown_story_figure_views(
        package.read_text(story_path),
        [view["id"] for view in manifest["figureViews"]],
        [figure["id"] for figure in manifest["figures"]],
    )
    if problem is not None:
        raise LimelightError(f"Story document {story_path!r}: {problem}")


def _signature_check_lines(checks: Sequence[Any]) -> list[str]:
    by_document: dict[str, list[Any]] = {}
    for check in checks:
        by_document.setdefault(check.document_path, []).append(check)

    lines: list[str] = []
    for document_path, document_checks in by_document.items():
        failures = [check for check in document_checks if not check.ok]
        if failures:
            reasons = ", ".join(f"signature from {check.signer} failed ({check.reason})" for check in failures)
            lines.append(f"INVALID {document_path}: {reasons}")
        else:
            signers = ", ".join(check.signer for check in document_checks)
            lines.append(f"OK {document_path}: signed by {signers}")
    return lines


def _default_pdf_output_path(input_path: Path) -> Path:
    # Shared with the app's File -> Export to PDF so both name the file the same
    # way.
    from .pdf_export import default_pdf_path

    return default_pdf_path(input_path)


def _rolling_build_pdf_output_paths(input_path: Path, version: str, manifest_text: str) -> tuple[Path, Path]:
    from .reader import package_stem

    sha8 = hashlib.sha256(manifest_text.encode("utf-8")).hexdigest()[:8]
    parent = input_path.parent
    stem = package_stem(input_path)
    versioned_path = parent / f"{stem}-{version}-{sha8}.pdf"
    symlink_path = parent / f"{stem}.pdf"
    return versioned_path, symlink_path


def _create_or_replace_symlink(symlink_path: Path, target_path: Path) -> None:
    if symlink_path.is_symlink() or symlink_path.exists():
        symlink_path.unlink()
    try:
        symlink_path.symlink_to(target_path.name)
    except OSError as error:
        print(
            f"WARNING: could not create symlink {symlink_path} -> {target_path.name}: {error} "
            "(creating symlinks on Windows requires Developer Mode or admin rights)"
        )


_NO_THRESHOLD = object()


def _rasterize_threshold(value: str) -> Any:
    if value.strip().lower() == "never":
        return _NO_THRESHOLD
    try:
        return int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{value!r} is not a number of points or 'never'") from None


def _figure_pdf_options(pdf_settings: dict[str, Any], rasterize_above: Any, raster_dpi: int | None) -> Any:
    """The settings file's figure options, with whatever the command line said on top."""

    from .pdf_export import FigurePdfOptions

    options = FigurePdfOptions.from_settings(pdf_settings)
    if rasterize_above is not None:
        threshold = None if rasterize_above is _NO_THRESHOLD else rasterize_above
        options = FigurePdfOptions(rasterize_above_points=threshold, raster_dpi=options.raster_dpi)
    if raster_dpi is not None:
        options = FigurePdfOptions(rasterize_above_points=options.rasterize_above_points, raster_dpi=raster_dpi)
    return options


def _run_pdf(
    paths: Sequence[str],
    *,
    rolling_build: bool = False,
    figure_options: Any = None,
    allow_downloads: bool = False,
) -> int:
    import os

    ss.downloads("never")

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

    try:
        from PySide6.QtWidgets import QApplication

        # The same pipeline the app's File -> Export to PDF uses, so a story exported
        # here and one exported from the app are the same document.
        from .pdf_export import PdfExportError, write_story_pdf
        from .qt_app import story_pdf_renderers
    except ImportError as error:
        from .app import GUI_MISSING_MESSAGE

        print(f"pdf: {GUI_MISSING_MESSAGE} ({error})", file=sys.stderr)
        return 1

    QApplication.instance() or QApplication(sys.argv[:1])

    failed = False
    for raw_path in paths:
        input_path = Path(raw_path)
        try:
            package = open_limelight(raw_path)
        except (FileNotFoundError, LimelightError, ss.Error) as error:
            print(f"FAILED {raw_path}: {error}")
            failed = True
            continue

        try:
            manifest = package.manifest_json()
            datasets = package.datasets(manifest)
            validate_manifest_semantics(manifest, datasets)
            _download(list(datasets.values()), allow_downloads)
            runtime = LimelightRuntime(package, manifest)
            try:
                renderers = story_pdf_renderers(runtime, figure_options)
                if rolling_build:
                    document_version = manifest["project"].get("documentVersion") or "0"
                    output_path, symlink_path = _rolling_build_pdf_output_paths(
                        input_path, document_version, package.manifest_text()
                    )
                    problems = write_story_pdf(runtime, renderers, output_path)
                    _create_or_replace_symlink(symlink_path, output_path)
                else:
                    output_path = _default_pdf_output_path(input_path)
                    problems = write_story_pdf(runtime, renderers, output_path)
                if problems:
                    # The PDF is written, with a notice where each figure
                    # should be, but it is not the document: a build that
                    # takes it as one would ship a report missing figures.
                    print(f"FAILED {raw_path} -> {output_path}: {len(problems)} figure(s) could not be drawn")
                    for problem in problems:
                        print(f"  {problem}")
                    failed = True
                else:
                    print(f"OK {raw_path} -> {output_path}")
            finally:
                runtime.close()
        except (LimelightError, PdfExportError, OSError, ss.Error) as error:
            print(f"FAILED {raw_path}: {error}")
            failed = True

    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
