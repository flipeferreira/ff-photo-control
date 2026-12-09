import unittest,tempfile
from pathlib import Path
from datetime import datetime,timedelta
from unittest.mock import patch
from PIL import Image,ImageDraw,ImageFilter
from ff_photo_control import scan_fps,scan_blur,scan_blur_folder,move_stage,approved_only,Photo,select_photos,sharpness

class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.src=Path(self.tmp.name)/'orig'; self.fps=Path(self.tmp.name)/'fps'; self.blur=Path(self.tmp.name)/'blur'
        for d in (self.src,self.fps,self.blur):d.mkdir()
    def jpeg(self,i,blur=False,exif=True):
        im=Image.new('L',(800,640),130); draw=ImageDraw.Draw(im)
        for x in range(0,800,24):
            for y in range(0,640,24):
                if (x//24+y//24)%2:draw.rectangle((x,y,x+11,y+11),fill=30)
        if blur:im=im.filter(ImageFilter.GaussianBlur(8))
        meta=Image.Exif()
        if exif:meta[0x010f]='Canon';meta[0x8769]={0x9003:'2026:12:07 08:00:01',0x9291:f'{i*50:03d}'}
        p=self.src/f'IMG_{i:04}.JPG';im.save(p,exif=meta,quality=95);return p
    def test_two_stages_and_approval(self):
        originals={p.name:p.read_bytes() for p in [self.jpeg(i,blur=i in (0,9)) for i in range(20)]}
        unknown=self.jpeg(30,exif=False)
        r=scan_fps(self.src);self.assertEqual((len(r['keep']),len(r['excess']),len(r['skipped'])),(10,10,1))
        self.assertEqual(move_stage(r['excess'],self.fps,'FPS')[:2],(10,[]))
        self.assertEqual(len(list(self.src.glob('*.JPG'))),11)
        with patch('ff_photo_control.sharpness',wraps=sharpness) as score:
            b=scan_blur(r['keep'],3.0)
            self.assertEqual({c.args[0] for c in score.call_args_list},{p.path for p in r['keep']})
            self.assertEqual(len(b['candidates']),2)
        self.assertEqual(approved_only(b['candidates'],set()),[])
        chosen=b['candidates'][0];other=b['candidates'][1]
        selected=approved_only(b['candidates'],{chosen.path})
        self.assertEqual(move_stage(selected,self.blur,'DESFOQUE_APROVADO',scores=b['scores'])[:2],(1,[]))
        self.assertFalse(chosen.path.exists());self.assertTrue(other.path.exists());self.assertTrue(unknown.exists())
        for p in list(self.fps.glob('*.JPG'))+list(self.blur.glob('*.JPG')):self.assertEqual(p.read_bytes(),originals[p.name])
    def test_standalone_blur_includes_all_jpegs_without_fps(self):
        originals=[self.jpeg(i,blur=i in (0,19)) for i in range(20)]
        unknown=self.jpeg(30,blur=True,exif=False)
        with patch('ff_photo_control.select_photos',side_effect=AssertionError('FPS must not run')):
            b=scan_blur_folder(self.src,3.0)
        self.assertEqual(len(b['scores']),21)
        self.assertEqual({p.path for p in b['candidates']},{originals[0],originals[19],unknown})
        self.assertEqual(len(list(self.src.glob('*.JPG'))),21)
        self.assertFalse(list(self.fps.iterdir()))
        self.assertEqual(approved_only(b['candidates'],set()),[])
        selected=approved_only(b['candidates'],{unknown})
        self.assertIsNone(selected[0].time)
        before=unknown.read_bytes()
        self.assertEqual(move_stage(selected,self.blur,'DESFOQUE_APROVADO',scores=b['scores'])[:2],(1,[]))
        self.assertEqual((self.blur/unknown.name).read_bytes(),before)
        self.assertTrue(originals[0].exists())
        self.assertTrue(originals[19].exists())
    def test_standalone_empty_and_invalid(self):
        self.assertEqual(scan_blur_folder(self.src,3)['scores'],{})
        (self.src/'bad.jpg').write_bytes(b'invalid')
        b=scan_blur_folder(self.src,3)
        self.assertEqual(len(b['errors']),1)
        self.assertFalse(b['candidates'])
        self.assertTrue((self.src/'bad.jpg').exists())
    def test_collision(self):
        for i in range(12):self.jpeg(i)
        r=scan_fps(self.src);p=r['excess'][0]; target=self.fps/p.path.name;target.write_bytes(b'existing');data=p.path.read_bytes()
        moved,err,report=move_stage(r['excess'],self.fps,'FPS');self.assertEqual((moved,len(err)),(1,1));self.assertEqual(target.read_bytes(),b'existing');self.assertEqual(p.path.read_bytes(),data);self.assertTrue(report.exists())
    def test_changed_file(self):
        p=self.jpeg(0);r=scan_fps(self.src);p.write_bytes(b'changed');b=scan_blur(r['keep'],3);self.assertEqual(len(b['errors']),1);self.assertFalse(b['candidates'])
        self.assertEqual(move_stage(r['keep'],self.blur,'DESFOQUE_APROVADO')[0],0);self.assertEqual(p.read_bytes(),b'changed')
    def test_rolling(self):
        dt=datetime(2026,12,7,8);p=[Photo(Path(f'{i}.jpg'),dt+timedelta(seconds=i//10),900000+i*1000 if i<10 else (i-10)*1000,()) for i in range(20)];k,e,prec,peak=select_photos(p)
        self.assertEqual((len(k),len(e),prec,peak),(10,10,True,10));self.assertTrue(all(sum(0<=(q.time-x.time).total_seconds()<1 for q in k)<=10 for x in k))
    def test_canon_r8_mpo_regression(self):
        fractions=['00','07','12','17','38','45','50','55','60','75','83','88','93']
        for i,sub in enumerate(fractions,6049):
            im=Image.new('RGB',(160,160),120)
            meta=Image.Exif()
            meta[0x010f]='Canon'; meta[0x0110]='Canon EOS R8'
            meta[0x8769]={0x9003:'2026:12:08 06:37:30',0x9291:sub}
            im.save(self.src/f'IMG_{i}.JPG',format='MPO',save_all=True,append_images=[im],exif=meta)
        r=scan_fps(self.src)
        self.assertEqual(r['skipped'],[])
        self.assertEqual([p.path.name for p in r['keep']],[f'IMG_{i}.JPG' for i in range(6049,6059)])
        self.assertEqual([p.path.name for p in r['excess']],[f'IMG_{i}.JPG' for i in range(6059,6062)])
        self.assertEqual(len(scan_blur_folder(self.src,3)['scores']),13)
    def test_first_ten(self):
        dt=datetime(2026,12,7,8)
        photos=[Photo(Path(f'IMG_{i:04}.jpg'),dt,i*50000,()) for i in range(14)]
        k,e,_,_=select_photos(list(reversed(photos)))
        self.assertEqual(k,photos[:10])
        self.assertEqual(e,photos[10:])
    def test_mixed_exif_does_not_disable_rolling(self):
        dt=datetime(2026,12,7,8)
        photos=[Photo(Path(f'{i}.jpg'),dt,700000+i*40000,()) for i in range(7)]
        photos += [Photo(Path(f'{i+7}.jpg'),dt+timedelta(seconds=1),i*40000,()) for i in range(7)]
        unknown=Photo(Path('99.jpg'),dt+timedelta(seconds=5),None,())
        k,e,prec,_=select_photos(photos+[unknown])
        self.assertFalse(prec)
        self.assertEqual(k,photos[:10]+[unknown])
        self.assertEqual(e,photos[10:])
    def test_uncertain_adjacent_seconds(self):
        dt=datetime(2026,12,7,8)
        photos=[Photo(Path(f'{i:02}.jpg'),dt+timedelta(seconds=i//7),None,()) for i in range(21)]
        k,e,_,_=select_photos(photos)
        self.assertEqual(len(k),17)
        self.assertEqual(len(e),4)
        for second in range(2):
            self.assertLessEqual(sum(dt+timedelta(seconds=second)<=p.second<=dt+timedelta(seconds=second+1) for p in k),10)
    def test_exact_one_second_boundary(self):
        dt=datetime(2026,12,7,8)
        photos=[Photo(Path(f'{i}.jpg'),dt+timedelta(seconds=i//10),0,()) for i in range(20)]
        k,e,_,_=select_photos(photos)
        self.assertEqual(len(k),20)
        self.assertFalse(e)
    def test_missing_fraction(self):
        dt=datetime(2026,12,7,8);p=[Photo(Path(f'{i}.jpg'),dt,None,()) for i in range(25)];k,e,prec,peak=select_photos(p);self.assertEqual((len(k),len(e),prec,peak),(10,15,False,25))
    def test_under_limit(self):
        for i in range(3):self.jpeg(i)
        r=scan_fps(self.src);self.assertEqual(len(r['keep']),3);self.assertFalse(r['excess']);self.assertEqual(move_stage([],self.fps,'FPS')[:2],(0,[]))
if __name__=='__main__':unittest.main()
