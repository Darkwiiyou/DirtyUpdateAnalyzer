"""Shared game identity and x64 PE section reader."""
import struct
from game_files import digest, pe_identity, steam_identity

GOOD = "7de2c8575898322ab337147cba25dfff372b83295862123b93fe945a0c8ca140"
CURRENT = "8c925a20d58b20dcbc3f771c275141bb1bd112b61261dfa49f98cb25d0f28d42"
KNOWN = {GOOD: ("27184849", "9b728dc85f75"), CURRENT: ("27212622", "d688fe6ae923"),
         "180d7ec06ff178c2ae2adbf7dee3d6d5cfc2d6e60701e0561c5132ae6148423e": ("27236198", "6567e33bb70c"),
         "bde071012dc9fd1dff41ebf5cc85c10862aa9f9600db3478d3d045487915f16f": ("27267753", "48a77946f76f"),
         "669f09a3627b38e7ca06119b6f39a6220142ea0dd7d417cf2765d531291c73e1": ("27290801", "5c25db8fe242"),
         "8555122314ab4b2a00a3540532561a20bfd71c6757a611952cdb72a008f2fcbd": ("27314317", "4b79ec0bbdee"),
         "7591b6ba38a780c349a2e4f73e5a85c415ec5369a78e1aa24fbd988fd9fdc481": ("27345207", "3c3449b46d64"),
         "e9b60553eff875a45072db1b701897813184771be79452bdeaaa447c6cc4c5ef": ("27397682", "2d4db417ddf2"),
         "23b81f87b20f689ab21103520d9e616d9dcbd7b0379f2bc5478297323ea14d24": ("27427751", "a6b08be93651"),
         "9f02cd8c62056b51927afb3ed1f094f2ffa8d0e5589c74083d604a2231cc906c": ("27535554", "8bc760ee0dcf"),
         "6161434fdf27273dc8df018da12a4fa0ee2c0e48658223e863aa693cc386d0c6": ("27601761", "c0b48cb517ec"),
         "d89a27086e3216095316de691b247a2f03c538ccd04f6ec7aaa48a646bdb8876": ("27634278", "778e4f870e24"),
         "d5d5657287bd2b4af0d50043383cdae79b471dfb2a3b7a1c868b30ab93712ae8": ("27678834", "b9b1e6c63227"),
         "e657244cd510d797dbb0f9dce853051fdbb509ecb1f228be1060a4d8a7b14dcc": ("27700264", "d92831bb5c11")}
SCHEMA = "dirttown.update-analyzer/1"


def identity(directory):
    exe = directory / "dirttown.exe"
    sha = digest(exe) if exe.is_file() else None
    steam = steam_identity(directory)
    build, revision = KNOWN.get(sha, (steam.get("build"), None))
    try:
        pe = pe_identity(exe)
    except (ValueError, OSError, struct.error) as exc:
        pe = {"error":str(exc)}
    return {"sha256": sha, "build": build, "revision": revision, "steam": steam, "pe": pe}


def pe_image(exe):
    data = exe.read_bytes()
    nt, = struct.unpack_from("<I", data, 60)
    if data[nt:nt+4] != b"PE\0\0" or struct.unpack_from("<H",data,nt+4)[0] != 0x8664:
        raise ValueError("Expected an x64 PE game image")
    sections, = struct.unpack_from("<H",data,nt+6)
    opt, = struct.unpack_from("<H",data,nt+20)
    table = []
    for i in range(sections):
        size, base, raw, start = struct.unpack_from("<IIII",data,nt+24+opt+40*i+8)
        if start+raw > len(data):
            raise ValueError("Truncated PE section")
        table.append((base,base+raw,start))

    def span(rva, size):
        for base,end,start in table:
            if base <= rva and rva+size <= end:
                pos = start+rva-base
                return memoryview(data)[pos:pos+size]
        raise ValueError("Unmapped PE data range")

    directory, size = struct.unpack_from("<II",data,nt+24+112+8*3)
    image_base, = struct.unpack_from("<Q", data, nt+24+24)
    return span, directory, size, image_base, data, table
