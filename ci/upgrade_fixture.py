"""Make a tiny, inert predecessor MSI with the native UpgradeCode for hosted test runners."""
from pathlib import Path
import shutil
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'installer'))
import build as b

OLD = 'B081ACBA-5658-5DD0-8F9F-45827F16AC2B'


def make(output):
    output = output.resolve()
    output.mkdir()
    with tempfile.TemporaryDirectory() as directory:
        base = Path(directory)
        path = base/'Planner.wxs'
        shutil.copyfile(b.ROOT/'installer/Planner.wxs', path)
        b.native_package(path)
        b.icons(b.ROOT/'installer/unsplit.svg', base/'unsplit.ico')
        (base/'Stub.cs').write_text(
            '[assembly:System.Reflection.AssemblyFileVersion("0.1.31.0")]\n'
            'class Fixture { static int Main(){return 1;} }\n')
        (base/'LICENSE.txt').write_text('Upgrade fixture only')
        b.run('mcs','-platform:x64','-out:Unsplit.exe','Stub.cs',cwd=base)
        msi = output/'previous.msi'
        b.run('wixl','-a','x64','-D','ProductId='+OLD,'-D','MsiVersion=0.1.31',
              '-o',msi,'Planner.wxs',cwd=base)
        b.run('msibuild',msi,'-q',"UPDATE `File` SET `Version`='0.1.31.0' WHERE `File`='Planner'",cwd=base)
        (output/'previous.sha256').write_text(b.sha(msi) + '\n')


if __name__ == '__main__':
    make(Path(sys.argv[1]))
