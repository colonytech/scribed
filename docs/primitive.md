# scribed mark primitive

the scribed mark is the scribe letter, an s drawn as two curved passes around a retained invariant channel.

## construction

the mark's own description gives its construction.

- ordered source-to-voice construction with invariant centerline
- two curved passes, a retained invariant channel and tapered terminals as design abstractions

## frame

- viewbox `0 0 512 512`, one `<path id="mark">` with `fill-rule="evenodd"`, fill `#000000` in `assets/mark.svg` and `#ffffff` in `assets/mark-dark.svg`
- ink box `303.5 x 377`, centred on `(256, 256)`
- 2 closed subpaths in lowercase relative commands

## canon wrapper

- the drawing was carried from its `0 0 512 512` frame by a uniform scale of `1.00768` and a translation, so the longer side of its ink is 377 and its box centres on `(256, 256)`
- an overlay of the carried original and the new path agrees at iou `0.99998`, with no pixel differing by more than 32 levels
- the inner subpath runs against the outer one, so the nonzero rule leaves the same hole as the evenodd rule

## checks

- resvg renders the mark at 512, 64 and 32 px on `#ffffff` and `#000000`
- evenodd and nonzero renders match pixel for pixel
- the dark file differs from the light file in its fill value alone
