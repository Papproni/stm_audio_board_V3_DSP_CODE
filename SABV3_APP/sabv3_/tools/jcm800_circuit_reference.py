"""Independent nodal reference for the original Marshall JCM800 2203 stack.

Topology traced from the original Marshall drawing, not DSP equations:
https://schematicheaven.net/marshallamps/jcm800_lead_mstvol_100w_2203.pdf

Nodes (G is ground, V is the ideal upstream small-signal source, V=1):
    V -- source_ohms -- S       (S=V exactly when source_ohms is zero)
    S -- R15 33k -- A
    S -- C10 470p -- B
    A -- C11 22n -- C           C is treble bottom / bass top+wiper
    A -- C12 22n -- E           E is the separate MID WIPER
    B -- treble_upper -- F -- treble_lower -- C
    C -- bass_rheostat -- D     D is mid TOP, not mid wiper
    D -- mid_upper -- E -- mid_lower -- G
    F -- load_ohms -- G         output F / upstream voltage V

VR3 treble = 220k linear, VR5 bass = 1M log, VR4 mid = 22k linear.
Bass wiper is tied to its TOP terminal; mid wiper is NOT tied to top.
Controls here are physical fractions, NOT panel numbers, bytes or log tapers:
0..1 measures the wiper from the lower terminal. Bass active resistance is
bass*1M; treble and mid lower segments are fraction*full resistance, with
upper segments (1-fraction)*full resistance. Thus increasing bass increases
the rheostat, and increasing treble moves F towards B.

Every active pot segment is independently floored at 1 ohm. At an endpoint
one segment is therefore 1 ohm and the other remains the full nominal pot
value: their sum is nominal+1 ohm, intentionally, not an ideal short. The
physical-resistance entry points apply the same floor. Source resistance
zero, in contrast, is a true ideal voltage source and is never floored.

Only this passive small-signal RC network is represented. The default load
is the full 1M master pot to ground (output is BEFORE master attenuation).
Valve behavior, presence, clipping, power amp, and speaker/cabinet are absent.
All solves are directly at s=j*2*pi*f, with no discretization or normalization
of insertion loss. No numerical dependencies or firmware imports.
"""

import math


SLOPE_OHMS = 33000.0
TREBLE_CAP_FARADS = 470e-12
BASS_CAP_FARADS = 22e-9
MID_CAP_FARADS = 22e-9
TREBLE_POT_OHMS = 220000.0
BASS_POT_OHMS = 1000000.0
MID_POT_OHMS = 22000.0
MIN_POT_OHMS = 1.0


def solve_complex(matrix, rhs):
    """Solve a square complex system by partial-pivot Gaussian elimination.

    Inputs are copied. Exact singular pivots raise ValueError; no external
    numerical package or firmware coefficients are used.
    """
    size = len(rhs)
    if len(matrix) != size or any(len(row) != size for row in matrix):
        raise ValueError("matrix must be square and match rhs")
    rows = [[complex(value) for value in row] + [complex(value)]
            for row, value in zip(matrix, rhs)]
    for column in range(size):
        pivot = max(range(column, size), key=lambda i: abs(rows[i][column]))
        if rows[pivot][column] == 0:
            raise ValueError("singular nodal matrix")
        rows[column], rows[pivot] = rows[pivot], rows[column]
        for i in range(column + 1, size):
            factor = rows[i][column] / rows[column][column]
            rows[i][column] = 0j
            for j in range(column + 1, size + 1):
                rows[i][j] -= factor * rows[column][j]
    result = [0j] * size
    for i in range(size - 1, -1, -1):
        result[i] = (rows[i][size] - sum(rows[i][j] * result[j]
                                       for j in range(i + 1, size))) / rows[i][i]
    return result


def _nonnegative_real(name, value, *, positive=False):
    """Validate real circuit parameters before applying any regularization."""
    value = float(value)
    if not math.isfinite(value) or value < 0.0 or (positive and value == 0.0):
        requirement = "positive" if positive else "nonnegative"
        raise ValueError(f"{name} must be finite and {requirement}")
    return value


def pot_resistances(bass, mid, treble):
    """Convert physical wiper fractions into the five active pot segments.

    Out-of-range and nonfinite controls raise ValueError (never clipped).
    """
    bass, mid, treble = (_nonnegative_real(name, value) for name, value in
                         (("bass", bass), ("mid", mid), ("treble", treble)))
    if max(bass, mid, treble) > 1.0:
        raise ValueError("physical pot fractions must be in [0, 1]")
    return {
        "bass_ohms": max(MIN_POT_OHMS, bass * BASS_POT_OHMS),
        "mid_upper_ohms": max(MIN_POT_OHMS, (1.0-mid) * MID_POT_OHMS),
        "mid_lower_ohms": max(MIN_POT_OHMS, mid * MID_POT_OHMS),
        "treble_upper_ohms": max(MIN_POT_OHMS, (1.0-treble) * TREBLE_POT_OHMS),
        "treble_lower_ohms": max(MIN_POT_OHMS, treble * TREBLE_POT_OHMS),
    }


def solve_tone_stack_resistances(frequency_hz, *, bass_ohms,
                                mid_upper_ohms, mid_lower_ohms,
                                treble_upper_ohms, treble_lower_ohms,
                                source_ohms=0.0, load_ohms=1000000.0):
    """Return complex node voltages for explicit physical pot resistances.

    Values are ohms; each pot segment is floored at 1 ohm. The segment
    values may describe non-nominal pots. G=0 and upstream V=1 are included.
    All unknown nodes satisfy sum(y_branch*(v_node-v_neighbor))=0.
    Negative or nonfinite parameters raise ValueError; load must be >0.
    """
    frequency_hz = _nonnegative_real("frequency_hz", frequency_hz)
    source_ohms = _nonnegative_real("source_ohms", source_ohms)
    load_ohms = _nonnegative_real("load_ohms", load_ohms, positive=True)
    bass_ohms = max(MIN_POT_OHMS, _nonnegative_real("bass_ohms", bass_ohms))
    mid_upper_ohms = max(MIN_POT_OHMS, _nonnegative_real("mid_upper_ohms", mid_upper_ohms))
    mid_lower_ohms = max(MIN_POT_OHMS, _nonnegative_real("mid_lower_ohms", mid_lower_ohms))
    treble_upper_ohms = max(MIN_POT_OHMS, _nonnegative_real("treble_upper_ohms", treble_upper_ohms))
    treble_lower_ohms = max(MIN_POT_OHMS, _nonnegative_real("treble_lower_ohms", treble_lower_ohms))
    s = 2j * math.pi * frequency_hz
    branches = [
        ("S", "A", 1.0/SLOPE_OHMS),
        ("S", "B", s*TREBLE_CAP_FARADS),
        ("A", "C", s*BASS_CAP_FARADS),
        ("A", "E", s*MID_CAP_FARADS),
        ("B", "F", 1.0/treble_upper_ohms),
        ("F", "C", 1.0/treble_lower_ohms),
        ("C", "D", 1.0/bass_ohms),
        ("D", "E", 1.0/mid_upper_ohms),
        ("E", "G", 1.0/mid_lower_ohms),
        ("F", "G", 1.0/load_ohms),
    ]
    known = {"G": 0j, "V": 1.0+0j}
    nodes = list("ABCDEF")
    if source_ohms == 0.0:
        known["S"] = 1.0+0j
    else:
        nodes.append("S")
        branches.append(("S", "V", 1.0/source_ohms))
    indices = {name: i for i, name in enumerate(nodes)}
    size = len(nodes)
    matrix = [[0j] * size for _ in nodes]
    rhs = [0j] * size
    for left, right, admittance in branches:
        for node, neighbor in ((left, right), (right, left)):
            if node not in indices:
                continue
            i = indices[node]
            matrix[i][i] += admittance
            if neighbor in indices:
                matrix[i][indices[neighbor]] -= admittance
            else:
                rhs[i] += admittance * known[neighbor]
    known.update(zip(nodes, solve_complex(matrix, rhs)))
    return known


def solve_tone_stack(frequency_hz, bass, mid, treble,
                     source_ohms=0.0, load_ohms=1000000.0):
    """Return all node voltages for physical normalized pot positions."""
    return solve_tone_stack_resistances(
        frequency_hz, **pot_resistances(bass, mid, treble),
        source_ohms=source_ohms, load_ohms=load_ohms)


def tone_response(frequency_hz, bass, mid, treble,
                  source_ohms=0.0, load_ohms=1000000.0):
    """Return complex V(F)/V(upstream) at a nonnegative frequency in Hz.

    bass, mid and treble are physical normalized 0..1 fractions, with no
    taper mapping. DC returns zero. See module docstring for node topology
    and the explicit 1-ohm pot-endpoint convention.
    """
    return solve_tone_stack(frequency_hz, bass, mid, treble,
                            source_ohms, load_ohms)["F"]


def tone_response_resistances(frequency_hz, *, bass_ohms,
                              mid_upper_ohms, mid_lower_ohms,
                              treble_upper_ohms, treble_lower_ohms,
                              source_ohms=0.0, load_ohms=1000000.0):
    """Complex transfer using explicit active pot segments (ohms)."""
    return solve_tone_stack_resistances(
        frequency_hz, bass_ohms=bass_ohms,
        mid_upper_ohms=mid_upper_ohms, mid_lower_ohms=mid_lower_ohms,
        treble_upper_ohms=treble_upper_ohms, treble_lower_ohms=treble_lower_ohms,
        source_ohms=source_ohms, load_ohms=load_ohms)["F"]
