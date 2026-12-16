// GD32F103CBT6. RAM only. PB12 WS, PB13 CLK, PB14 DIN, PA2 marker.
typedef unsigned int u32;
#define R(a) (*(volatile u32 *)(a))
#define CTL R(0x40021000)
#define CFG R(0x40021004)
#define EN R(0x40021018)
#define A R(0x40010800)
#define AO R(0x4001080c)
#define AS R(0x40010810)
#define AC R(0x40010814)
#define B R(0x40010c04)
#define BI R(0x40010c08)
#define BO R(0x40010c0c)
#define BS R(0x40010c10)
#define BC R(0x40010c14)
#define DEM R(0xe000edfc)
#define DW R(0xe0001000)
#define NOW R(0xe0001004)
#define COUNT R(0x20000000)
#define STOP R(0x20000004)
#define LATE R(0x20000008)
#define STATE R(0x2000000c)
#define BLOCKS R(0x20000010)
#define CLK 8192u
#define WS 4096u
static inline void until(u32 t){while((int)(NOW-t)<0){}}
__attribute__((noreturn)) void microphone_probe(void){
    u32 saved_en=EN, cfg=CFG, dwt=DW, dem=DEM;
    u32 late=0, done=0;
    COUNT=0; STOP=0; LATE=0; STATE=1;
    EN|=12;
    u32 a=A, ao=AO,b=B,bo=BO;
    AC=4; A=(a&~0xf00u)|0x300;
    BC=CLK|16384; BS=WS; B=(b&~0xfff0000u)|0x8330000;
    CFG=0x081c0400;
    CTL|=1u<<24;
    for(u32 n=100000;!(CTL&(1u<<25));--n) if(!n)goto finish;
    CFG|=2;
    for(u32 n=100000;(CFG&12)!=8;--n) if(!n)goto finish;
    DEM|=1u<<24; DW|=1;
    u32 edge=NOW+1000, pos=0;
    volatile short *samples=(volatile short *)0x20000100;
    // 8 x 960 samples, wrapped every 0.64 s. Bounded even if host disappears.

    // Edge work must fit in 125 cycles. Keep the hot path branch-free.
    #define HIGH() do {until(edge); if((int)(NOW-edge)>35)late++; BS=CLK;} while(0)
    #define LOW() do {until(edge+51); BC=CLK; edge+=125;} while(0)
    #define TICK() do {HIGH(); LOW();} while(0)
    u32 mark=0, next=14400, complete=15360, frame=0;
    const u32 limit=BLOCKS;
    while(done<limit && done<750){
        BC=WS;
        if(mark){until(edge-20);AS=4;}
        TICK();
        u32 value=0;
        for(u32 i=0;i<16;i++){
            HIGH();
            value=2*value+((BI>>14)&1);
            LOW();
        }
        for(u32 i=0;i<15;i++) TICK();
        BS=WS;
        TICK();
        AC=4;
        TICK();
        if(frame>=14400)samples[pos++]=(short)value;
        TICK();
        if(pos>=7680)pos=0;
        TICK();
        mark=(++frame==next);
        TICK();
        if(mark)next+=240;
        TICK();
        if(frame==complete){
            ++done;
            complete+=960;
        }
        TICK();
        COUNT=done;
        TICK();
        LATE=late;
        TICK();
        if(STOP)break;
        for(u32 i=0;i<23;i++) TICK();
    }
finish:
    CFG&=~3u;
    while(CFG&12){}
    CTL&=~(1u<<24);
    while(CTL&(1u<<25)){}
    CFG=cfg;
    A=a; AO=(AO&~4u)|(ao&4);
    B=b; BO=bo; EN=saved_en;
    DW=dwt; DEM=dem;
    STATE=done?0x444f4e45:0xdead;
    for(;;)__asm volatile("bkpt #0");
}
