# Check a calculation

Use Python 3.11 or newer with the standard library. Supply the inputs,
formula, units and acceptance criteria independently of the stated answers.
Keep the specification out of candidate inputs. This checks arithmetic and
dimensions. You still need to verify the formula, input evidence, tolerances
and applicable requirements.

## Try an invented example

Save the following as `spec.json` outside the checkout. The example values
and thresholds are arbitrary.

```json
{
  "inputs": {
    "force": {"value": 2, "unit": "kN"},
    "width": {"value": 50, "unit": "mm"},
    "length": {"value": 2, "unit": "cm"}
  },
  "checks": [{
    "id": "pressure",
    "expression": ["/", "force", ["*", "width", "length"]],
    "unit": "MPa",
    "absolute": 0.01,
    "relative": 0,
    "maximum": 2
  }]
}
```

Save this as `stated.json` alongside it.

```json
{"pressure": {"value": 2000, "unit": "kPa"}}
```

From an environment with the package installed, run this in the data folder.

```sh
python3 -m englib check-calculation spec.json stated.json
```

The recomputed 2 MPa equals 2000 kPa. The report is
`{"total": 1, "passed": 1, "omitted": 0, "issues": [[]]}`.
Change the stated value to 2005. Its error is only 0.005 MPa, but it exceeds
the maximum. Now `passed` is zero and `issues` is `[["stated_out_of_bounds"]]`.

## Define and interpret checks

- Supply a nonempty input mapping and a nonempty list of checks with unique
  IDs. An expression is an input name or a list `[operator, left, right]`.
  Use `+`, `-`, `*` or `/`. Both operands are expressions. Declare constants as
  inputs. Every input must be used. No source code or text formulas run.
- Each check requires both tolerances as nonnegative numbers. After converting
  both values to the check's unit, the absolute difference must be at most
  `max(absolute, relative * abs(recomputed))`. Use 0.01 for a relative tolerance
  of one percent. Set both to zero for equality. Optional `minimum` and
  `maximum` are inclusive, in the check's unit, and apply independently to
  both values. Tolerance never widens these bounds.
- The stated mapping contains only check IDs and quantities. Each entry in
  `issues` belongs to the corresponding check in list order. An empty list
  passes. Possible issues are `omitted`, `incompatible_unit`, `outside_tolerance`,
  `calculated_out_of_bounds` and `stated_out_of_bounds`. Compare `passed` with
  `total` for acceptance. The command exits successfully for a completed
  comparison even if some checks fail.
- Invalid input stops the comparison. This includes unknown units, unknown IDs,
  unrecognized fields, duplicate JSON keys, incompatible addition, subtraction
  or result dimensions, division by zero and missing tolerances. A known unit
  of the wrong dimension on a stated answer fails that check.

Supported unit symbols are case-sensitive. Use `1` or `%` for ratios, `g` or
`kg` for mass, `mm`, `cm`, `m`, `mm2`, `cm2`, `m2`, `L`, `m3` for geometry, and
`s`, `m/s`, `m/s2`, `kg/m3`, `N`, `kN`, `Pa`, `kPa` or `MPa` for other quantities.
Equal dimensions do not establish equal physical meaning.

The Python API is `englib.calculation.check_calculation(spec, stated)` on the
same structures. It raises `englib.model.LibraryError` for invalid data. The
CLI reads decimals exactly and the verifier uses rational arithmetic. Supply
`int` or `decimal.Decimal` for exact Python inputs. Finite floats use their
string representation, which cannot recover lost precision. Input numbers
allow up to 512 coefficient digits and an absolute decimal exponent of 512.
Each expression allows 511 nodes, 32 levels below the root and up to 8192
bits per numerator or denominator for each operation's result in SI units.
