-- Limelight v1 public language reference.
--
-- This file is the stable import point. The numbered files split the reference
-- by topic, but example manifests should usually import this file.

let Core       = ./limelight-v1-00-core.dhall

let Document   = ./limelight-v1-01-document.dhall

let Figure     = ./limelight-v1-05-figure.dhall

let Assets     = ./limelight-v1-06-assets.dhall

-- The top-level project.dhall value.
--
-- Validation happens after Dhall parsing and normalization:
--
-- 1. Check compatible `limelightVersion`.
-- 2. Check ID spelling and uniqueness.
-- 3. Check package paths.
-- 4. Resolve references.
-- 5. Load every dataset: each a seriessource recording (an .ssrec file),
--    whose `id` is the name a figure refers to it by.
-- 6. Read every figure's document and check it against the datasets
--    (pfig.check); across figures, one view and one parameter of each id.
-- 7. Validate story document references and the assets they name.
-- 8. Validate asset file fingerprints.
-- 9. Validate fonts and the typography that names them.
let Manifest =
      { limelightVersion : Core.Version
      , project : Document.Project
      , metadata : List Document.Metadata
      -- The paths of the datasets' .ssrec files inside the package
      -- (`datasets/<id>.ssrec`, each beside its files): seriessource
      -- RecordingSpecs, never written in Dhall. Each recording's `id` is the
      -- name artists refer to it by (`id['column']`); two with one id are an
      -- error. Every array has block checks.
      , datasets : List Text
      -- The paths of the figures' documents inside the package
      -- (`figures/<id>.json`): each a figure package's document, pfig's
      -- `spec.json` (lightspeed/pfig/doc/pfig-format.md), never written in
      -- Dhall: the figure, its views and the control parameters it uses,
      -- referring to the datasets it draws by id.
      , figures : List Text
      , assets : List Assets.ImageAsset
      , codeTokens : List Assets.CodeTokens
      , fonts : List Document.Font
      , story : Document.Story
      }

-- Each imported module's own export record is re-exported here as-is (no
-- field-name collisions across them) rather than hand-listing every type
-- again - that manual list is exactly what kept going stale whenever a type
-- was added, renamed, or moved between files.
in    Core
   // Document
   // Figure
   // Assets
   // { Manifest = Manifest }
