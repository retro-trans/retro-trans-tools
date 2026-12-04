typedef unsigned int u32;
typedef unsigned short u16;
typedef unsigned char u8;
extern int DelayThread(u32), CpuSuspendIntr(int*), CpuResumeIntr(int);
extern int voice_trans(int,void*,u32,u32), original_transfer(u32*);
extern int cd_read(u32,u32,void*,void*), cd_sync(int), cd_error(void);
struct Thread {u32 attr,option;void(*entry)(void*);u32 stack,priority;};
extern int CreateThread(struct Thread*),StartThread(int,void*);
#define RING 0xe0000u
#define HALF (RING/2)
#define BLOCK 16384u
/* Only our generated code is distributed. Original imports/prologues are
 * verified against the user's module before this adapter is installed. */
struct Config {u32 key,initial_lba,lba,bytes,loop_start,loop_end,preloaded_bytes,enabled;};
__attribute__((used)) struct Config config[102];
struct State {u32 magic;volatile u32 active,busy;int tid;u32 spu,lba,bytes,position,last_half,write_half,written,refills,underruns,voice,polls,error,nax,env;};
__attribute__((used)) volatile struct State state={0x5a544247};
static u8 input[BLOCK+2048] __attribute__((aligned(64)));
static u8 transfer[BLOCK] __attribute__((aligned(64)));
static u32 loop_start,loop_end;
static volatile u32 paused;
static u32 address(u32 c,u32 v,u32 reg){volatile u16*p=(volatile u16*)(0xbf9001c0u+c*1024+v*12+reg);return ((u32)p[0]<<17)|((u32)p[1]<<1);}
static int position(void){
 for(u32 c=0;c<2;c++)for(u32 v=0;v<24;v++){
  u32 env=*(volatile u16*)(0xbf90000au+c*1024+v*16),n=address(c,v,8);
  if(env && address(c,v,0)==state.spu && n>=state.spu && n<state.spu+RING){state.voice=c*24+v+1;state.env=env;state.nax=n;return n-state.spu;}
 }return -1;
}
static int data(u32 offset,u32 n){
 u32 done=0;u8 mode[4]={0,1,0,0};
 while(done<n){
  u32 p=state.position,part=n-done,left=loop_end-p,skip=p&2047;
  if(!left){
   if(loop_start<loop_end){state.position=loop_start;continue;}
   for(u32 i=done;i<n;i++)transfer[i]=0;
   break;
  }
  if(part>left)part=left;
  int ok=0;
  for(int retry=0;retry<100;retry++){
   if(!state.active)return -1;
   if(cd_read(state.lba+(p>>11),(part+skip+2047)>>11,input,mode)){cd_sync(0);if(!cd_error()){ok=1;break;}}
   DelayThread(5000);
  }
  if(!ok){state.error=4;return -1;}
  for(u32 i=0;i<part;i++)transfer[done+i]=input[skip+i];
  done+=part;p+=part;state.position=p;
 }
 for(u32 i=0;i<n;i+=16)transfer[i+1]=2;
 if(offset==0)transfer[1]=6;
 if(offset+n==RING)transfer[n-15]=3;
 return 0;
}
static void worker(void*unused){
 (void)unused;
 for(;;){
  DelayThread(5000);if(!state.active || paused)continue;
  state.busy=1;state.polls++;
  if(!state.active){state.busy=0;continue;}
  int pos=position();if(pos<0){state.busy=0;continue;}
  u32 half=(u32)pos/HALF;
  if(half!=state.last_half){
   if(state.written<HALF){state.underruns++;state.error=1;state.active=0;state.busy=0;continue;}
   state.write_half=state.last_half;state.written=0;state.last_half=half;
  }
  if(state.written<HALF){
   u32 offset=state.write_half*HALF+state.written,n=HALF-state.written;if(n>BLOCK)n=BLOCK;
   if(data(offset,n) || voice_trans(1,transfer,state.spu+offset,n)){if(!state.error)state.error=2;state.active=0;}
   else{state.written+=n;if(state.written==HALF)state.refills++;}
  }
  state.busy=0;
 }
}
static void stop_for(u32 address,u32 size){
 paused=1;
 /* Serialize all transfers with the worker's one shared DMA channel. */
 while(state.busy)DelayThread(1000);
 if(state.active && address<state.spu+RING && state.spu<address+size)state.active=0;
}
static int begin(struct Config*entry,u32*desc){
 paused=1;while(state.busy)DelayThread(1000);state.active=0;
 u32 local[8];for(int i=0;i<8;i++)local[i]=desc[i];
 extern u32 bgm_lba;
 local[5]=(entry->initial_lba-bgm_lba)*2048;local[6]=RING;local[7]=0;
 int result=original_transfer(local);if(result<0){paused=0;return result;}
 state.spu=desc[3];state.lba=entry->lba;state.bytes=entry->bytes;
 loop_start=entry->loop_start;loop_end=entry->loop_end;
 state.position=RING;
 if(state.position>=loop_end)state.position=loop_start<loop_end ? loop_start+(RING-loop_end)%(loop_end-loop_start) : loop_end;
 state.last_half=0;state.written=HALF;state.refills=state.underruns=state.voice=state.polls=state.error=0;
 if(!state.tid){struct Thread t={0x2000000,0,worker,4096,0x60};int tid=CreateThread(&t);if(tid<=0){state.error=3;paused=0;return -1;}state.tid=tid;StartThread(tid,0);}
 state.active=1;paused=0;return desc[6];
}
__attribute__((used)) int bg_transfer(u32*desc){
 for(u32 i=0;i<102;i++)if(config[i].enabled && config[i].key==desc[5])return begin(&config[i],desc);
 stop_for(desc[3],desc[6]);int result=original_transfer(desc);paused=0;return result;
}
extern int original_memory(u32*);
__attribute__((used)) int bg_memory(u32*desc){
 for(u32 i=0;i<102;i++)if(config[i].enabled && config[i].preloaded_bytes==desc[2] && desc[3]==0x5010){
  return begin(&config[i],desc)<0 ? -1 : 0;
 }
 stop_for(desc[3],desc[2]);int result=original_memory(desc);paused=0;return result;
}
__asm__(".set noreorder\n.globl original_transfer\noriginal_transfer:\naddiu $sp,$sp,-0x48\nsw $ra,0x3c($sp)\nj 0x9d0\nnop\n");
__asm__(".set noreorder\n.globl original_memory\noriginal_memory:\naddiu $sp,$sp,-0x18\nmove $v0,$a0\nj 0xd18\nnop\n");
__asm__(".balign 4\n.word 0x41e00000,0,0x101\n.ascii \"thbase\\0\\0\"\n.globl DelayThread\nDelayThread:\njr $ra\naddiu $zero,$zero,33\n.word 0,0\n");
void*memcpy(void*dst,const void*src,u32 n){volatile u8*d=dst;const volatile u8*s=src;for(u32 i=0;i<n;i++)d[i]=s[i];return dst;}
