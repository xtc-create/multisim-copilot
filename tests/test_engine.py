"""python -m pytest tests  (or python tests/test_engine.py). Engine checks that need no Multisim."""
import os, random, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
from multisim_copilot import container, dcl, xmlio


def test_dcl_roundtrip():
    rnd = random.Random(1)
    for n in (0, 1, 3, 100, 5000, 70000):
        data = bytes(rnd.choice(b'abcab<>\n ') for _ in range(n))
        assert dcl.explode(dcl.implode(data))[0] == data


def test_template_roundtrip():
    path = os.path.join(os.path.dirname(container.__file__), 'data', 'empty.ms14')
    xml = container.read(path)
    assert xmlio.serialize(xmlio.parse(xml)) == xml
    assert container.read(container.write(xml)) == xml


def test_strings():
    assert xmlio.unstr(xmlio.s('4.7kΩ')) == '4.7kΩ'
    assert xmlio.s('1k') == '&ASC1k'


if __name__ == '__main__':
    for k, f in list(globals().items()):
        if k.startswith('test_'):
            f(); print('ok', k)
