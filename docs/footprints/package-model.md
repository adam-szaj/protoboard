# Model pakietów

Aktualna dokumentacja, przykłady definicji i diagramy przepływu znajdują się
w jednym przewodniku: [Komponenty i pakiety](../components-and-packages.md).


### DIP ICs, sockets and switch banks

`dip_ic` and `wdip_ic` leave routing clearance below the raised IC body.
`dip_ic_socket`, `wdip_ic_socket` and `dip_switch` are flush housings:
their body encloses the pin rows and blocks routing on the mounting side.
The opposite side remains available. Package blocking is combined with the
component definition's `body_blocks_routing` flag; selecting a socket therefore
changes collision constraints without changing the logical component.

Socket and switch width is the pin-row spacing plus 1.25 mm; length is the DIP
body length plus 1 mm. The longitudinal body axis follows the pin rows even for
short, wide packages. Socket renderers draw a lighter graphite notched housing
below the ordinary dark DIP IC; switches have a red housing and one slider per
pin pair. Library DIP choices automatically gain a corresponding socket choice
with the same logical pin mapping. Existing default package addresses are kept.

### Package display labels

A package may declare a `label_template`, inherited through `extends` and
replaceable by a derived definition:

```yaml
name: dip_ic
kind: dip_ic
extends: prism_dil
label_template: "DIP-{pins.count}"
```

The socket kind uses `"DIP-{pins.count}-socket"`; wide kinds use the `WDIP-`
prefix. Templates may also be plain text, such as `"TO-220"`. Placeholders
reference scalar fields by dotted mapping paths. They are resolved after
generation, using concrete values rather than the `auto`/`null` declarations
retained for Properties. Expressions, indexing, conversions and format
specifications are unsupported; malformed or unknown fields produce a package
definition error.

The rendered `display_label` is presentation metadata. Catalogue addresses,
including `/std`, remain unchanged. The picker and Properties use the rendered
label, falling back to an option's authored name when no template exists.
Single-variant families appear as leaves; multi-variant families remain grouped.
An explicit option `group` overrides automatic grouping; `group: ""` disables it.
Recently used choices obtain their current package label when available.
