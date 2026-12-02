"""Synthetic pixels only, no desktop or MCP dependency."""
import unittest
from PIL import Image, ImageDraw
from pixels import inspect

class PixelTests(unittest.TestCase):
    def board(self):
        im=Image.new('RGB',(800,600),'#edf1f3');d=ImageDraw.Draw(im)
        for x,col in [(48,'#144fc8'),(432,'#be3489')]:
            d.rectangle((x,150,x+255,277), fill=col)
            d.rectangle((x,278,x+255,305), fill='white' if x==48 else '#333333')
            for j in range(3):
                for i in range(6):
                    xx=x+112+i*22;yy=314+j*48;d.rectangle((xx,yy,xx+17,yy+23),fill='white' if x==432 and i==j else '#181818')
            for i in range(4):
                xx=x+i*64;d.rectangle((xx,506,xx+63,525),fill='white' if i%2 else '#101010')
        return im
    def test_reads_each_latched_channel(self):
        self.assertEqual(inspect(self.board())[0],{'counts':{'A':[0,0,0],'B':[1,2,4]},'hover':'A'})
    def test_ignores_nonfixture_blue_pixel(self):
        im=self.board();im.putpixel((700,500),(10,60,245))
        self.assertEqual(inspect(im)[0]['hover'],'A')
    def test_rejects_missing_key(self):
        im=self.board();ImageDraw.Draw(im).rectangle((48,506,302,525),fill='gray')
        with self.assertRaises(ValueError):inspect(im)
    def test_rejects_ambiguous_bit(self):
        im=self.board();ImageDraw.Draw(im).rectangle((160,314,177,337),fill='gray')
        with self.assertRaises(ValueError): inspect(im)
if __name__=='__main__':unittest.main()
