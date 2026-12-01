from PIL import Image, ImageDraw
im=Image.new('RGBA',(256,256),(0,0,0,0))
d=ImageDraw.Draw(im)
d.rounded_rectangle((5,5,250,250), radius=48, fill='#275c88')
for x,y,w in [(54,57,148),(92,107,110),(54,157,148)]:
    d.rounded_rectangle((x,y,x+w,y+22),radius=7,fill='white')
im.save('app.ico', sizes=[(s,s) for s in (16,24,32,48,64,128,256)])
