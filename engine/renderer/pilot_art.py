"""Procedural set dressing for the shipping pilot, in landscape screen coordinates."""
import math
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFilter, ImageFont

CREAM = '#fff2d8'
INK = '#173333'
GOLD = '#ffca78'


@lru_cache(None)
def font(size):
    return ImageFont.load_default(size=size)


def bottle(canvas, x, base, size, scale=1):
    w, h = round(size*.48), size
    top = base-h
    shadow = Image.new('RGBA',canvas.size)
    ImageDraw.Draw(shadow).ellipse((x-w*.35,base-5,x+w*1.7,base+11),fill=(24,19,12,85))
    canvas.paste(shadow.filter(ImageFilter.GaussianBlur(5*scale)),mask=shadow.filter(ImageFilter.GaussianBlur(5*scale)).getchannel('A'))
    d=ImageDraw.Draw(canvas)
    mask=Image.new('L',(w,h))
    ImageDraw.Draw(mask).rounded_rectangle((0,18*scale,w-1,h-1),radius=w//4,fill=255)
    glass=Image.new('RGB',(w,h)); g=ImageDraw.Draw(glass)
    for j in range(w):
        light=math.sin(math.pi*j/w)**.65
        glint=math.exp(-((j/w-.24)/.06)**2)
        g.line((j,0,j,h),fill=(round(71+96*light+46*glint),round(53+61*light+48*glint),round(33+19*light+35*glint)))
    canvas.paste(glass,(x,top),mask)
    d.rounded_rectangle((x+w*.32,top+5*scale,x+w*.68,top+22*scale),3*scale,fill=INK)
    d.line((x+w*.5,top+8*scale,x+w*.5,top-3*scale,x+w*.85,top-3*scale),fill=INK,width=5*scale)
    d.rectangle((x+4*scale,top+h*.48,x+w-4*scale,top+h*.81),fill=CREAM)
    d.text((x+w/2,top+h*.65),'SOAP',font=font(max(10,w//4)),anchor='mm',fill=INK)


def slip(d,x,y,w,title,lines):
    h=42+len(lines)*29
    d.rectangle((x+5,y+6,x+w+5,y+h+6),fill='#816f59')
    d.rectangle((x,y,x+w,y+h),fill='#fff8e9')
    for j in range(x,x+w-5,8):
        d.polygon([(j,y+h),(j+4,y+h+4),(j+8,y+h)],fill='#fff8e9')
    d.text((x+13,y+10),title,font=font(15),fill=INK)
    d.line((x+12,y+32,x+w-12,y+32),fill='#9f9b87')
    for j,(name,value) in enumerate(lines):
        yy=y+43+j*29
        d.text((x+12,yy),name,font=font(15),fill=INK)
        d.text((x+w-12,yy),value,font=font(16),fill=INK,anchor='rt')


@lru_cache(4)
def set_art(i, output_scale=1):
    # Rasterize scenery above delivery resolution, then filter the completed layer.
    k = output_scale * 2
    width, height = 640*k, 360*k
    im=Image.new('RGB',(width,height))
    d=ImageDraw.Draw(im)
    def coords(*values):
        return tuple(v*k for v in values)
    def polygon(points,color):
        d.polygon([coords(x,y) for x,y in points],fill=color)
    kitchen=i in (6,7,9,11)
    dark=i in (0,5,8,10)
    a,b=((26,58,63),(11,32,39)) if dark else ((242,220,176),(184,153,118))
    for y in range(height):
        d.line((0,y,width,y),fill=tuple(round(v+(u-v)*y/height) for v,u in zip(a,b)))
    if kitchen:
        for x in range(0,641,64): d.line(coords(x,0,x,234),fill='#ceba99',width=k)
        for y in range(10,235,42): d.line(coords(0,y,640,y),fill='#ceba99',width=k)
        d.arc(coords(460,102,530,193),180,360,fill='#5e7772',width=10*k)
        d.rectangle(coords(520,146,530,228),fill='#607c77')
    elif not dark:
        for x in range(30,640,119):
            polygon([(x,0),(x+72,0),(x-26,203),(x-103,203)],'#f2ddb4')
    polygon([(0,237),(640,215),(640,360),(0,360)],'#917153' if dark else '#bd946b')
    if i in (0,1,2,3,6,7,9,11):
        bottle(im,480*k,266*k,(132 if kitchen else 115)*k,k)
        if not kitchen:
            polygon([(379,183),(427,162),(465,180),(419,202)],'#e5be85')
            polygon([(379,183),(419,202),(419,256),(379,234)],'#bb875c')
            polygon([(419,202),(465,180),(465,234),(419,256)],'#936644')
    return im.resize((640*output_scale,360*output_scale),Image.Resampling.LANCZOS)
