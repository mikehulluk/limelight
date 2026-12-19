-- Limelight v1 figure axes spec types.
--
-- Axes specs contain located axis bindings, axis data types, and axes actions.

let Core        = ./limelight-v1-00-core.dhall

let Types       = ./limelight-v1-05-figure-00-types.dhall

let PlotArtists = ./limelight-v1-05-figure-12-figurespec-plotartists.dhall

let AxisScale = < Linear | Log >

-- A discrete axis places one row (or column) per category. Non-empty,
-- `categories` fixes their order, and every value drawn on the axis must be
-- one of them; empty, categories follow first appearance across the axes'
-- artists.
let AxisDataType =
      < continuous : { unit : Optional Text, scale : AxisScale }
      | discrete : { categories : List Text }
      | timeSeries : { calendar : Optional Text }
      >

-- Panels whose axes name the same `shareGroup` pan and zoom together on that
-- axis. An x-axis with none is linked to every other such x-axis in its
-- figure, so a stack of panels reads as one; a y-axis with none is linked to
-- nothing. `inverted = Some True` draws the axis from high to low (an
-- image's row 0 at the top).
let AxisSpec =
      { id : Types.AxisSpecId
      , label : Optional Core.DisplayText
      , shareGroup : Optional Types.AxisGroupId
      , inverted : Optional Bool
      , dataType : AxisDataType
      }

let AxisLimit =
      < AxisLimitXUtcTime : { xStart : Text, xEnd : Text }
      | AxisLimitXFloat : { xLower : Double, xUpper : Double }
      | AxisLimitYUtcTime : { yStart : Text, yEnd : Text }
      | AxisLimitYFloat : { yLower : Double, yUpper : Double }
      >

let PlotPoint = { x : Double, y : Double }

let PlotArrow = { start : PlotPoint, end : PlotPoint }

let AxesDecorator =
      < AxesDecoratorAnnotation :
          { arrow : PlotArrow
          , label : Optional Core.DisplayText
          , color : Optional Text
          -- "start" (the default) or "middle": where an arrow's label is.
          , labelAt : Optional Text
          , labelOffsetDx : Optional Double
          , labelOffsetDy : Optional Double
          }
      -- A vertical band between two x values, or a single dotted line when
      -- the bounds are equal. `floatingLabel` is written beside it, inside
      -- the axes.
      | AxesDecoratorVSpan :
          { xLimit : AxisLimit
          , floatingLabel : Optional Core.DisplayText
          , color : Optional Text
          , alpha : Optional Double
          , linewidth : Optional Double
          }
      -- The same, horizontal: a band between two y values, or a single
      -- dotted line when the bounds are equal.
      | AxesDecoratorHSpan :
          { yLimit : AxisLimit
          , floatingLabel : Optional Core.DisplayText
          , color : Optional Text
          , alpha : Optional Double
          , linewidth : Optional Double
          }
      -- A shaded box in data coordinates, bounded on both axes. Like a VSpan
      -- it decorates the data without changing the axes' limits. Having both
      -- `xLimit` and `yLimit` is what tells it apart from a VSpan or an
      -- HSpan once dhall-to-json has flattened the union, so both are
      -- required.
      | AxesDecoratorRect :
          { xLimit : AxisLimit
          , yLimit : AxisLimit
          , floatingLabel : Optional Core.DisplayText
          , color : Optional Text
          , alpha : Optional Double
          }
      >

let AxesAction = < AxesActionAddData : PlotArtists.PlotArtist | AxesActionSetLimits : AxisLimit | AxesActionAddDecorator : AxesDecorator >

-- One panel of a figure. Panels without a `frame` are stacked top to bottom
-- in list order, their margins fitted to their labels automatically, each
-- as tall as its `heightRatio` (1 when absent) says relative to the others.
-- A `frame` places the panel exactly, in normalized figure coordinates, the
-- way matplotlib's `add_axes` does - for panels side by side, or an inset -
-- and leaves its margins to the author.
-- `legend = Some False` leaves the panel's legend out; otherwise it has one
-- whenever an artist on it is labelled.
let AxesSpec =
      { id : Types.AxesSpecId
      , frame : Optional Types.Frame
      , heightRatio : Optional Double
      , legend : Optional Bool
      , title : Optional Core.DisplayText
      , caption : Optional Core.DisplayText
      , xAxis : AxisSpec
      , yAxis : AxisSpec
      , actions : List AxesAction
      }

in  { AxisDataType = AxisDataType
    , AxisScale = AxisScale
    , AxisSpec = AxisSpec
    , AxisLimit = AxisLimit
    , PlotPoint = PlotPoint
    , PlotArrow = PlotArrow
    , AxesDecorator = AxesDecorator
    , AxesAction = AxesAction
    , AxesSpec = AxesSpec
    }
