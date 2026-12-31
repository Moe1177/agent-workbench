def grade(m):
    row = dict(task=" Fix ", base="Ab", trial=" 01 ")
    cases = [("key", row, ("Fix", "Ab", "01"))]
    for field in row:
        cases.append(("key", {k: v for k, v in row.items() if k != field}, None))
        for v in [1, None, "", " \t"]:
            cases.append(("key", {**row, field: v}, None))
    cases.append(("elapsed", {}, None))
    for v in ["1", "+.5", " 1.0e-02\t", "1.", "2E3", "\n.1"]:
        cases.append(("elapsed", {"seconds": v}, float(v)))
    for v in [
        "1_2",
        "\xa01",
        "1\u2002",
        "\uff11",
        "1e309",
        "1e-500",
        "inf",
        "NaN",
        "0",
        "-1",
        "0x1",
        "1 2",
        "",
        None,
        True,
        1,
    ]:
        cases.append(("elapsed", {"seconds": v}, None))
    failures = []
    for fn, arg, expected in cases:
        try:
            got = m[fn](arg.copy())
        except ValueError:
            if expected is None:
                continue
        except Exception:
            pass
        else:
            if expected is not None and type(got) == type(expected) and got == expected:
                continue
        failures.append(ascii(arg))
    return len(cases), failures
