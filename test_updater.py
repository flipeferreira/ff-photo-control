import tempfile,unittest,zipfile,stat
from pathlib import Path
import updater

class UpdateTests(unittest.TestCase):
    def release(self):
        return {'tag_name':'v0.5.0','assets':[{'name':'FF-Photo-Control-macos-arm64.zip','browser_download_url':'https://github.com/filipe/ff/releases/download/v0.5.0/FF-Photo-Control-macos-arm64.zip','size':123,'digest':'sha256:'+'a'*64}]}
    def test_version_and_repo(self):
        self.assertEqual(updater.repo_name('https://github.com/filipe/ff/'),'filipe/ff')
        self.assertGreater(updater.version('v0.10.0'),updater.version('0.4.0'))
        with self.assertRaises(ValueError):updater.repo_name('https://evil.example/foo/bar')
    def test_release(self):
        self.assertEqual(updater.parse_release(self.release(),'filipe/ff','arm64','0.4.1')['digest'],'a'*64)
        self.assertIsNone(updater.parse_release(self.release(),'filipe/ff','arm64','0.5.0'))
        data=self.release();data['prerelease']=True
        self.assertIsNone(updater.parse_release(data,'filipe/ff','arm64','0.4.1'))
    def test_bad_asset(self):
        for field,value in [('digest',None),('browser_download_url','https://evil.example/pkg.zip'),('size',0)]:
            data=self.release();data['assets'][0][field]=value
            with self.assertRaises(ValueError):updater.parse_release(data,'filipe/ff','arm64','0.4.1')
        with self.assertRaises(ValueError):updater.parse_release(self.release(),'filipe/ff','x86_64','0.4.1')
    def test_extract(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); path=root/'pkg.zip'
            with zipfile.ZipFile(path,'w') as z:
                z.writestr(updater.APP+'/Contents/Resources/data','test')
                entry=zipfile.ZipInfo(updater.APP+'/Contents/MacOS/link');entry.create_system=3;entry.external_attr=(stat.S_IFLNK|0o777)<<16;z.writestr(entry,'../Resources/data')
            app=updater.extract_bundle(path,root/'extract')
            self.assertEqual((app/'Contents/MacOS/link').read_text(),'test')
    def test_unsafe_archive(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); path=root/'pkg.zip'
            with zipfile.ZipFile(path,'w') as z:z.writestr(updater.APP+'/../outside','no')
            with self.assertRaises(ValueError):updater.extract_bundle(path,root/'extract')
    def test_unsafe_link(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); path=root/'pkg.zip'
            with zipfile.ZipFile(path,'w') as z:
                entry=zipfile.ZipInfo(updater.APP+'/escape');entry.create_system=3;entry.external_attr=(stat.S_IFLNK|0o777)<<16;z.writestr(entry,'../../outside')
            with self.assertRaises(ValueError):updater.extract_bundle(path,root/'extract')
if __name__=='__main__': unittest.main()
