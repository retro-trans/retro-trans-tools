typedef unsigned int u32;
typedef unsigned short u16;
typedef unsigned char u8;
extern int DelayThread(u32), CpuSuspendIntr(int*), CpuResumeIntr(int);
extern int Ngysnd_DmaGetFreeChannel(void), Ngysnd_DmaReturnChannel(int);
extern int ngyHSyn_VoiceTrans(int,void*,u32,u32);
extern int Ngycdvd_OpenLsn(u32*,u32,u32,u32), Ngycdvd_Sync(u32,u32), Ngycdvd_Close(u32,u32);
extern int Ngycdvd_Read(u32,void*,u32,u32,u32,u32,u32,u32);
extern void original_transfer(u32,u32,u32,u32,u32,u32,u32,u32,u32,u32,u32);
struct Thread {u32 attr,option; void(*entry)(void*);u32 stack_size,priority;};
extern int CreateThread(struct Thread*), StartThread(int,void*);
#define RING 0xe0000u
#define HALF (RING/2)
#define BLOCK 16384u
struct Config {u32 key,initial_lba,lba,bytes,loop_start,loop_end,reserved,enabled;};
__attribute__((used)) struct Config config[86];
struct State {u32 magic;volatile u32 active,busy;int tid;u32 spu,lba,bytes,position,last_half,write_half,written,refills,underruns,voice,polls,error;};
__attribute__((used)) volatile struct State state={0x52544247};
static u8 input[BLOCK+2048] __attribute__((aligned(64)));
static u8 transfer[BLOCK] __attribute__((aligned(64)));
static u32 loop_start,loop_end;
static u32 address(u32 core,u32 voice,u32 reg) {
 volatile u16 *p=(volatile u16*)(0xbf9001c0u+core*1024+voice*12+reg);
 return ((u32)p[0]<<17)|((u32)p[1]<<1);
}
static int position(void) {
 for(u32 c=0;c<2;c++)for(u32 v=0;v<24;v++){
  if(*(volatile u16*)(0xbf90000au+c*1024+v*16) && address(c,v,0)==state.spu){
   u32 n=address(c,v,8);
   if(n>=state.spu && n<state.spu+RING){state.voice=c*24+v+1;return (int)(n-state.spu);}
  }
 }
 return -1;
}
static int sync(u32 handle){
 for(int retry=0;retry<1000;retry++){
  int result=Ngycdvd_Sync(handle,1);
  if(!result)return 0;
  if(result<0)return -1;
  DelayThread(5000);
 }
 return -1;
}
static int read_lsn(u32 lba,u32 bytes){
 u32 handle=0;
 Ngycdvd_OpenLsn(&handle,lba,bytes,1);
 if(sync(0))return -1;
 Ngycdvd_Read(handle,input,0,bytes,0x100,1,1,1);
 int result=sync(handle);
 Ngycdvd_Close(handle,1);
 if(sync(handle))result=-1;
 return result;
}
static int data(u32 offset,u32 n){
 u32 done=0;
 while(done<n){
  u32 p=state.position,part=n-done,left=loop_end-p,skip=p&2047;
  if(!left){
   if(loop_start<loop_end){state.position=loop_start;continue;}
   for(u32 i=done;i<n;i++)transfer[i]=0;
   break;
  }
  if(part>left)part=left;
  if(read_lsn(state.lba+(p>>11),(part+skip+2047)&~2047u)){state.error=4;return -1;}
  for(u32 i=0;i<part;i++)transfer[done+i]=input[skip+i];
  done+=part;p+=part;state.position=p;
 }
 for(u32 i=0;i<n;i+=16)transfer[i+1]=2;
 if(offset==0)transfer[1]=6;
 if(offset+n==RING)transfer[n-15]=3;
 return 0;
}
static void worker(void *unused){
 (void)unused;
 for(;;){
  DelayThread(5000);
  if(!state.active)continue;
  state.busy=1;state.polls++;
  if(!state.active){state.busy=0;continue;}
  int pos=position();
  if(pos<0){state.busy=0;continue;}
  u32 half=(u32)pos/HALF;
  if(half!=state.last_half){
   if(state.written<HALF){state.underruns++;state.error=1;state.active=0;state.busy=0;continue;}
   state.write_half=state.last_half;state.written=0;state.last_half=half;
  }
  if(state.written<HALF){
   int intr;CpuSuspendIntr(&intr);int channel=Ngysnd_DmaGetFreeChannel();CpuResumeIntr(intr);
   if(channel>=0){
    u32 offset=state.write_half*HALF+state.written;
    u32 size=HALF-state.written;if(size>BLOCK)size=BLOCK;
    int result=data(offset,size);
    if(!result)result=ngyHSyn_VoiceTrans(channel,transfer,state.spu+offset,size);
    Ngysnd_DmaReturnChannel(channel);
    if(result){if(!state.error)state.error=2;state.active=0;}
    else{state.written+=size;if(state.written==HALF)state.refills++;}
   }
  }
  state.busy=0;
 }
}
__attribute__((used)) void bg_transfer(u32 a,u32 b,u32 c,u32 d,u32 e,u32 f,u32 dest,u32 size,u32 off,u32 mode,u32 src){
 struct Config *entry=0;
 for(u32 i=0;i<86;i++)if(config[i].enabled && mode==5 && config[i].key==*(u32*)src && size==RING){entry=&config[i];break;}
 if((state.active && dest<state.spu+RING && dest+size>state.spu)||entry){
  state.active=0;while(state.busy)DelayThread(1000);
 }
 if(!entry){original_transfer(a,b,c,d,e,f,dest,size,off,mode,src);return;}
 u32 lba=entry->initial_lba;
 original_transfer(a,b,c,d,e,f,dest,size,0,5,(u32)&lba);
 state.spu=dest;state.lba=entry->lba;state.bytes=entry->bytes;
 loop_start=entry->loop_start;loop_end=entry->loop_end;state.position=RING;
 if(state.position>=loop_end)state.position=loop_start<loop_end ? loop_start+(RING-loop_end)%(loop_end-loop_start) : loop_end;
 state.last_half=0;state.written=HALF;state.refills=0;state.underruns=0;state.voice=0;state.polls=0;state.error=0;
 if(!state.tid){
  struct Thread t={0x2000000,0,worker,4096,0x60};
  int tid=CreateThread(&t);
  if(tid<=0){state.error=3;return;}
  state.tid=tid;StartThread(tid,0);
 }
 state.active=1;
}
__asm__(".set noreorder\n.globl original_transfer\noriginal_transfer:\naddiu $sp,$sp,-0x38\nsw $ra,0x34($sp)\nj 0x6bc0\nnop\n");
void *memcpy(void *dst,const void *src,u32 n){volatile u8*d=dst;const volatile u8*s=src;for(u32 i=0;i<n;i++)d[i]=s[i];return dst;}


