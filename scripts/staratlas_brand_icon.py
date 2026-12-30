"""Original geometric StarAtlas mark; deterministic ICO with seven PNG sizes."""
import struct,zlib

def _chunk(kind,data):
    return struct.pack(">I",len(data))+kind+data+struct.pack(">I",zlib.crc32(kind+data)&0xffffffff)

def png(size):
    pixels=[]
    for y in range(size):
        row=bytearray([0])
        for x in range(size):
            u=(x+.5)/size-.5;v=(y+.5)/size-.5
            if u*u+v*v>.46**2:c=(0,0,0,0)
            elif abs(u)+abs(v)<.31:c=(114,224,198,255) if v>=-.13 else (249,205,120,255)
            elif u*u+v*v>.40**2:c=(114,224,198,255)
            else:c=(20,39,54,255)
            if abs(u)+abs(v)<.075:c=(20,39,54,255)
            row.extend(c)
        pixels.append(row)
    return b"\x89PNG\r\n\x1a\n"+_chunk(b"IHDR",struct.pack(">IIBBBBB",size,size,8,6,0,0,0))+_chunk(b"IDAT",zlib.compress(b"".join(pixels),9))+_chunk(b"IEND",b"")

def icon_bytes():
    sizes=(16,24,32,48,64,128,256);images=[png(n) for n in sizes];offset=6+16*len(sizes)
    header=bytearray(struct.pack("<HHH",0,1,len(sizes)))
    for n,data in zip(sizes,images):
        header.extend(struct.pack("<BBBBHHII",n%256,n%256,0,0,1,32,len(data),offset));offset+=len(data)
    return bytes(header)+b"".join(images)

def write_icon(path):
    path.write_bytes(icon_bytes());return path
