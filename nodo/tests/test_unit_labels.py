import shutil
import subprocess
import tempfile
from pathlib import Path
import unittest


class UnitLabelsTests(unittest.TestCase):
    def test_utf8_and_byte_limits(self):
        compiler = shutil.which('clang++') or shutil.which('g++')
        self.assertIsNotNone(compiler)
        source = Path(__file__).resolve().parents[1] / 'src'
        program = r'''
#include "unit_label.h"
#include <cassert>
int main() {
    for (auto text : {"", "°C", "% HR", "Hz", "m/s²", "µµµµ", "12345678"}) assert(unitlabel::valid(text));
    for (auto text : {"µµµµµ", "123456789", "bad\nunit", "\xc0\xaf", "\xed\xa0\x80", "\xf4\x90\x80\x80", "\xc2"}) assert(!unitlabel::valid(text));
}
'''.replace('#include <cassert>', '#include <cassert>\n#include <initializer_list>')
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            (path/'test.cpp').write_text(program)
            subprocess.run([compiler, '-std=c++17', '-I', str(source), str(path/'test.cpp'), '-o', str(path/'test')], check=True, capture_output=True)
            subprocess.run([str(path/'test')], check=True, capture_output=True)
