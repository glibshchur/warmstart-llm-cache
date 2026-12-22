import warmstart


def test_package_installs_and_imports():
    # Guards the src/ layout: if packaging breaks, this fails before anything else does.
    assert warmstart.__version__ == "0.1.0"
