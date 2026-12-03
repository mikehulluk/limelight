-- Limelight v1 dataset types.
--
-- Sources describe bundled data available to Limelight.

let Core = ./limelight-v1-00-core.dhall

let CoreData = ./limelight-v1-02-coredata.dhall

let ArraySchema = CoreData.ArraySchema

let Index = CoreData.Index

-- First eight lowercase hexadecimal characters of the package file's SHA-256
-- digest. This is a compact cache invalidation hint, not a security boundary.
let SourceFileFingerprint =
      { path : Text
      , sha256Prefix8 : Text
      }

-- Where a bundled source's data came from. Every field is optional since
-- provenance is often not known (e.g. synthetic example data).
let SourceProvenance =
      { origin : Optional Text
      , releaseDate : Optional Text
      , url : Optional Text
      }

let IndexedTableFromCsv =
      { id : Core.Id
      , title : Optional Core.DisplayText
      , path : Text
      , fileFingerprints : List SourceFileFingerprint
      -- The declared shape of the table before it is loaded: which named
      -- arrays it has, and the Index they share. Row count is not declared -
      -- it's a fact about loaded data, cheap to learn on first load, and the
      -- viewer can cache it from there rather than the schema carrying it up
      -- front.
      , schema : Optional (List ArraySchema)
      , header : Bool
      , index : Index
      , provenance : Optional SourceProvenance
      , signatures : List Core.DocumentSignature
      }

-- An HDF5-backed source for very large (e.g. billion-point) time series. The
-- `path` file is opened directly by the large-series LOD pyramid cache
-- rather than loaded row-by-row like IndexedTableFromCsv. Each entry in
-- `yArrays` names a value array (`schema.name`, matched against
-- `table['column']` bindings) and the HDF5 dataset backing it (`dataset`):
-- a 1-D dataset as it stands, or, with `column = Some j`, column j of a 2-D
-- dataset laid out rows x columns (row n of every column is sample n, so
-- one such dataset can back many arrays sharing the source's index without
-- being split up). Every array of a source has the same length.
-- Sample status: an array of integer codes beside the values, one per
-- sample, and a table on the source saying what each code means.
--
-- * `valid`: the sample is its value (a NaN value is still missing).
-- * `skip`: no sample was expected here - a channel read on every tenth
--   tick has nine skipped ticks in ten. The line joins the samples either
--   side, and nothing is marked.
-- * `absent`: a sample was expected and there is none, for the reason
--   `label` names. The line breaks; zoomed in, the gap gets `marker` in
--   `color` (default a red cross), and zoomed out, a tick at the foot of
--   the axes shows where.
--
-- Status is authoritative: a value under a code that is not `valid` is
-- ignored. A code the table does not declare fails `verify`. At most 30
-- codes of a source can mean `absent`. (Not `missing`: that is a Dhall
-- keyword.)
let StatusMeaning = < valid | skip | absent >

let StatusMarker = < cross | circle | square | triangle | diamond | none >

let StatusCode =
      { code : Integer
      , meaning : StatusMeaning
      , label : Text
      , marker : Optional StatusMarker
      , color : Optional Text
      }

-- Where an array's status codes are: a 1-D integer dataset, or `column` of a
-- 2-D one, as long as the array. Its codes mean what the source's
-- `statusCodes` say.
let HdfStatusBinding = { dataset : Text, column : Optional Natural }

let HdfArrayBinding =
      { schema : ArraySchema
      , dataset : Text
      , column : Optional Natural
      , status : Optional HdfStatusBinding
      }

-- An HDF5 file kept outside the package and downloaded when it is needed:
-- an https `url`, the file's full SHA-256 (64 lower-case hexadecimal
-- characters) and its size in bytes. A download is kept only if it is
-- exactly these bytes. The viewer asks the reader before fetching from a
-- host they have not said always to allow.
let RemoteFile = { url : Text, sha256 : Text, sizeBytes : Natural }

-- An HDF5 file on the reader's own computer, read where it is: its `path`
-- (absolute, or relative to the folder that holds the package), its full
-- SHA-256 and its size in bytes. Only a package opened as a `.llf.local`
-- folder may have one, and the file is read only if it is a regular file,
-- not on the network, and exactly these bytes. `LL bundle` copies it in.
let LocalFile = { path : Text, sha256 : Text, sizeBytes : Natural }

let IndexedTableFromHdf5 =
      { id : Core.Id
      , title : Optional Core.DisplayText
      , path : Text
      , fileFingerprints : List SourceFileFingerprint
      , yArrays : List HdfArrayBinding
      , index : Index
      , largeSeriesChunkSize : Natural
      -- What the codes of the arrays' `status` datasets mean; one table for
      -- the whole source. Empty for a source with no status.
      , statusCodes : List StatusCode
      -- `Some` for a file that is not in the package but at a URL; `path`
      -- is then only the file's name, and nothing is at it in the package.
      , remote : Optional RemoteFile
      -- `Some` for a file on this computer, in a `.llf.local` package; as
      -- with `remote`, nothing is at `path` in the package - it is where
      -- `LL bundle` puts the file. A source has `remote` or `local`, not both.
      , local : Optional LocalFile
      , provenance : Optional SourceProvenance
      , signatures : List Core.DocumentSignature
      }

-- Loading either Source variant produces one IndexedTable: the arrays
-- declared in `schema` (IndexedTableFromCsv) or `yArrays`
-- (IndexedTableFromHdf5), bound to the `index` each already declares. This is
-- a documentation contract, not an executable one; Dhall has no notion of
-- "load" or of IndexedTable as a type, since it holds actual data rather
-- than schema.
let Source = < csv : IndexedTableFromCsv | hdf : IndexedTableFromHdf5 >

in  { SourceFileFingerprint = SourceFileFingerprint
    , HdfArrayBinding = HdfArrayBinding
    , HdfStatusBinding = HdfStatusBinding
    , StatusCode = StatusCode
    , StatusMarker = StatusMarker
    , StatusMeaning = StatusMeaning
    , RemoteFile = RemoteFile
    , LocalFile = LocalFile
    , SourceProvenance = SourceProvenance
    , IndexedTableFromCsv = IndexedTableFromCsv
    , IndexedTableFromHdf5 = IndexedTableFromHdf5
    , Source = Source
    }
