set debuginfod enabled off
starti < mixed.txt
hbreak *0x400957
hbreak *0x400ada
continue
x/i $pc
x/i 0x400840
python import time,hashlib; inf=gdb.selected_inferior(); print('vm',hashlib.sha256(inf.read_memory(0x600320,0x14ea68)).hexdigest()); print('text',hashlib.sha256(inf.read_memory(0x400320,0xc58)).hexdigest()); t=time.perf_counter()
continue
python print('elapsed',time.perf_counter()-t)
x/7ug 0x402280
