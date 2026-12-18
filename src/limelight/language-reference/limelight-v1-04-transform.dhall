-- Limelight v1 transform types.
--
-- A Transform is optional, post-load machinery: it maps a dataset's column,
-- placed by its table's index (each dataset a seriessource recording, which
-- says what its rows' times are), onto another, e.g. via resampling,
-- aggregation, or filtering. It does not change the index - that is fixed
-- by the recording by the time a Transform would run. Version 1 has exactly one variant: `identity`, meaning no
-- transform is applied (the raw array is rendered as-is, via the min/max
-- envelope pyramid). Future variants (resampling, aggregation, etc.) would be
-- added here.
let Transform = < identity >

in  { Transform = Transform }
