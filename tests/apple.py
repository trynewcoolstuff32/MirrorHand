# SPDX-License-Identifier: FSL-1.1-MIT
"""How an iPhone turns key codes into characters, for tests.

The layouts of Apple stand here whole, each by itself, written by a script from a second reading of the sources in
ADR 0026. mirrorhand/keymap.py has them in a shorter form that comes from the first reading. A slip in one of the two
shows up as a difference.
"""

# Places from top left to bottom right: E00 to E12, D01 to D13, C01 to C11, B00 to B10, and their HID codes.
PLACES = [f"{row}{n:02}" for row, some in (("E", range(13)), ("D", range(1, 14)), ("C", range(1, 12)), ("B", range(11))) for n in some]
CODES = bytes.fromhex("351e1f20212223242526272d2e" "141a0815171c180c12132f3031" "041607090a0b0d0e0f3334" "641d1b0619051110363738")
SHIFT, OPTION, CTRL_CMD = 2, 4, 0x99
ENTER, BACKSPACE, TAB, SPACE = 0x28, 0x2A, 0x2B, 0x2C
LAYERS = {"": 0, "s": SHIFT, "o": OPTION, "so": SHIFT | OPTION}
# Each layout: the keys alone, with Shift, with Option, with both. A space: nothing that belongs in a text.
TABLES = {
    "ch": (
        "<1234567890'^qwertzuiopü¨$asdfghjklöä§yxcvbnm,.-",
        ">+\"*ç%&/()=?`QWERTZUIOPè!£ASDFGHJKLéà°YXCVBNM;:_",
        "≤±“#Ç[]|{}≠¿´œ∑€®†Ω°¡øπ§‘¶åß∂ƒ@ªº∆¬¢æﬁ¥≈©√∫~µ«…–",
        "≥∞”‹⁄[]\\ÒÔÚ ^ŒÁËÈÎÍÙıØ∏ÿ’•Åﬁﬂ‡‚·˜¯ˆ˘Æ‰Ÿ™ ◊ ˙˚»÷—",
    ),
    "ch-fr": (
        "<1234567890'^qwertzuiopè¨$asdfghjkléà§yxcvbnm,.-",
        ">+\"*ç%&/()=?`QWERTZUIOPü!£ASDFGHJKLöä°YXCVBNM;:_",
        "≤±“#Ç[]|{}≠¿´œ∑€®†Ω°¡øπ§‘¶åß∂ƒ@ªº∆¬¢æﬁ¥≈©√∫~µ«…–",
        "≥∞”‹⁄[]\\ÒÔÚ ^ŒÁËÈÎÍÙıØ∏ÿ’•Åﬁﬂ‡‚·˜¯ˆ˘Æ‰Ÿ™ ◊ ˙˚»÷—",
    ),
    "de": (
        "<1234567890ß´qwertzuiopü+#asdfghjklöä^yxcvbnm,.-",
        ">!\"§$%&/()=?`QWERTZUIOPÜ*'ASDFGHJKLÖÄ°YXCVBNM;:_",
        "≤¡“¶¢[]|{}≠¿'«∑€®†Ω¨⁄øπ•±‘å‚∂ƒ©ªº∆@œæ„¥≈ç√∫~µ∞…–",
        "≥¬”#£ﬁ^\\˜·¯˙˚»„‰¸˝ˇÁÛØ∏° ’ÅÍ™ÏÌÓıˆﬂŒÆ“‡ÙÇ◊‹›˘˛÷—",
    ),
    "fr": (
        "<&é\"'(§è!çà)-azertyuiop^$`qsdfghjklmù@wxcvbn,;:=",
        ">1234567890°_AZERTYUIOP¨*£QSDFGHJKLM%#WXCVBN?./+",
        "≤ ë“‘{¶«¡Çø}—æÂê®†Úºîœπô€@‡Ò∂ƒﬁÌÏÈ¬µÙ•‹≈©◊ß~∞…÷≠",
        "≥´„”’[å»ÛÁØ]–ÆÅÊ‚™ŸªïŒ∏Ô¥#Ω∑∆·ﬂÎÍË|Ó‰Ÿ›⁄¢√∫ı¿•\\±",
    ),
    "be": (
        "<&é\"'(§è!çà)-azertyuiop^$`qsdfghjklmù@wxcvbn,;:=",
        ">1234567890°_AZERTYUIOP¨*£QSDFGHJKLM%#WXCVBN?./+",
        "≤ ë“‘{¶«¡Çø}—æÂê®†Úºîœπô€@‡Ò∂ƒﬁÌÏÈ¬µÙ•‹≈©◊ß~∞…÷≠",
        "≥´„”’[å»ÛÁØ]–ÆÅÊ‚™ŸªïŒ∏Ô¥#Ω∑∆·ﬂÎÍË|Ó‰Ÿ›⁄¢√∫ı¿•\\±",
    ),
    "it": (
        "<1234567890'ìqwertyuiopè+ùasdfghjklòà\\zxcvbnm,.-",
        ">!\"£$%&/()=?^QWERTYUIOPé*§ASDFGHJKLç°|ZXCVBNM;:_",
        "≤«“‘¥~‹÷´`≠¡ˆ„Ω€®™æ¨œøπ[]¶åß∂ƒ∞∆ªº¬@#`∑†©√∫˜µ…•–",
        "≥»”’¢‰›⁄  ≈¿±‚ÀÈÌÒÆÙŒØ∏{}◊Å¯˘˙˚¸˝˛ˇÇ∞ı ‡ÁÉÍÓÚ ·—",
    ),
    "es": (
        "<1234567890'¡qwertyuiop`+çasdfghjklñ´ºzxcvbnm,.-",
        ">!\"·$%&/()=?¿QWERTYUIOP^*ÇASDFGHJKLÑ¨ªZXCVBNM;:_",
        "≤|@#¢∞¬÷“”≠´‚œæ€®†¥  øπ[]}å∫∂ƒ ™¶§ ~{\\Ω∑©√ß µ„…–",
        "≥ı˝•£‰ ⁄‘’≈¸˛ŒÆ€ ‡   Ø∏ˆ±»Å ∆ﬁﬂ ¯ˇ˘˜«°‹› ◊ ˙˚ …—",
    ),
    "pt": (
        "<1234567890'+qwertyuiopº´\\asdfghjklç~§zxcvbnm,.-",
        ">!\"#$%&/()=?*QWERTYUIOPª`|ASDFGHJKLÇ^±ZXCVBNM;:_",
        "≤ @€£‰¶÷[]≠§±œ∑æ®™¥†ıøπ°¨‹åß∂ƒ˙ˇ¯„‘¸˜§Ω«©√∫¬µ“…—",
        "≥¡ﬁﬂ¢∞•⁄{}≈¿◊Œ∑Æ®™¥‡˚Ø∏˚˝›Åß∆ƒ˙ˇ¯‚’˛ˆ±Ω»©√∫¬µ”·–",
    ),
    "br-abnt2": (
        "'1234567890-=qwertyuiop´[]asdfghjklç~\\zxcvbnm,.;",
        "\"!@#$%¨&*()_+QWERTYUIOP`{}ASDFGHJKLÇ^|ZXCVBNM<>:",
        "`¹²³£¢¬¶•∑º–§/?€®ŧ←↓→øþ´ªºæßðđ∆ħʝĸł·~∏Ω≈₢ʋ∫ŋµ≤≥…",
        "’¡½¾¼⅜¨⅞×·°—±\\¿€®Ŧ¥↑ıØÞ`ªºÆ§Ð◊˝Ħ& Łő^ă<>©Ʋ™Ŋµ«»…",
    ),
    "gb": (
        "`1234567890-=qwertyuiop[]\\asdfghjkl;'§zxcvbnm,./",
        "~!@£$%^&*()_+QWERTYUIOP{}|ASDFGHJKL:\"±ZXCVBNM<>?",
        "`¡€#¢∞§¶•ªº–≠œ∑´®†¥¨^øπ“‘«åß∂ƒ©˙∆˚¬…æ Ω≈ç√∫~µ≤≥÷",
        "Ÿ⁄™‹›ﬁﬂ‡°·‚—±Œ„‰ÂÊÁËÈØ∏”’»ÅÍÎÏÌÓÔ ÒÚÆ ÛÙÇ◊ıˆ˜¯˘¿",
    ),
    "us": (
        "`1234567890-=qwertyuiop[]\\asdfghjkl;'§zxcvbnm,./",
        "~!@#$%^&*()_+QWERTYUIOP{}|ASDFGHJKL:\"±ZXCVBNM<>?",
        "`¡™£¢∞§¶•ªº–≠œ∑´®†¥¨ˆøπ“‘«åß∂ƒ©˙∆˚¬…æ§Ω≈ç√∫˜µ≤≥÷",
        "`⁄€‹›ﬁﬂ‡°·‚—±Œ„´‰ˇÁ¨ˆØ∏”’»ÅÍÎÏ˝ÓÔ ÒÚÆ±¸˛Ç◊ı˜Â¯˘¿",
    ),
    "us-intl": (
        "`1234567890-=qwertyuiop[]\\asdfghjkl;'§zxcvbnm,./",
        "˜!@#$%ˆ&*()_+QWERTYUIOP{}|ASDFGHJKL:\"±ZXCVBNM<>?",
        "`¡™£¢∞§¶•ªº–≠œ∑´®†¥¨ˆøπ“‘«åß∂ƒ©˙∆˚¬…æ§Ω≈ç√∫˜µ≤≥÷",
        "`⁄€‹›ﬁﬂ‡°·‚—±Œ„´‰ˇÁ¨ˆØ∏”’»ÅÍÎÏ˝ÓÔ ÒÚÆ±¸˛Ç◊ı˜Â¯˘¿",
    ),
    "nl": (
        "`1234567890-=qwertyuiop[]\\asdfghjkl;'§zxcvbnm,./",
        "~!@#$%^&*()_+QWERTYUIOP{}|ASDFGHJKL:\"±ZXCVBNM<>?",
        "`¡€£¢∞§¶•ªº–≠œ∑´®†¥¨^øπ“‘«åß∂ƒ©˙∆˚¬…æ Ω≈ç√∫~µ≤≥÷",
        "Ÿ⁄™‹›ﬁﬂ‡°·‚—±Œ„‰ÂÊÁËÈØ∏”’»ÅÍÎÏÌÓÔ ÒÚÆ ÛÙÇ◊ıˆ˜¯˘¿",
    ),
    "se": (
        "<1234567890+´qwertyuiopå¨'asdfghjklöä§zxcvbnm,.-",
        ">!\"#€%&/()=?`QWERTYUIOPÅ^*ASDFGHJKLÖÄ°ZXCVBNM;:_",
        "≤©@£$∞§|[]≈±´•Ωé®†µüıœπ˙~™ ß∂ƒ¸˛√ªﬁøæ¶÷≈ç‹›‘’‚…–",
        "≥¡”¥¢‰¶\\{}≠¿`°˝É√‡˜ÜˆŒ∏˚^’◊∑∆∫¯˘¬ºﬂØÆ•⁄ˇÇ«»“”„·—",
    ),
    "no": (
        "<1234567890+´qwertyuiopå¨@asdfghjkløæ'zxcvbnm,.-",
        ">!\"#$%&/()=?`QWERTYUIOPÅ^*ASDFGHJKLØÆ§ZXCVBNM;:_",
        "≤©™£€∞§|[]≈±`•Ωé †µüıœπ˙~' ß∂ƒ¸˛√ªﬁöä€÷≈ç‹›‘’‚…–",
        "≥¡®¥¢‰¶\\{}≠¿ °˝É ‡˜ÜˆŒ∏˚^ ◊∑∆∫¯˘¬ºﬂÖÄŸ⁄ Ç«»“”„·—",
    ),
    "dk": (
        "<1234567890+´qwertyuiopå¨'asdfghjklæø$zxcvbnm,.-",
        ">!\"#€%&/()=?`QWERTYUIOPÅ^*ASDFGHJKLÆØ§ZXCVBNM;:_",
        "≤¡“§£∞™¶[]≠±'°∑é®†¥ü|œπ‘~@ªß∂ƒ©«‹∆¬äö Ω…ç√∫ñµ‚·–",
        "≥¯”$¢‰˜\\{}≈¿⁄•˚ÉÂ‡ŸÜıŒ∏’^ºÊˇ˘ﬁÁ»›˝ﬂÄÖ'¸˙Ç◊ËÑ˛„÷—",
    ),
    "fi": (
        "<1234567890+´qwertyuiopå¨'asdfghjklöä§zxcvbnm,.-",
        ">!\"#€%&/()=?`QWERTYUIOPÅ^*ASDFGHJKLÖÄ°ZXCVBNM;:_",
        "≤©@£$∞§|[]≈±´•Ωé®†µüıœπ˙~™ ß∂ƒ¸˛√ªﬁøæ¶÷≈ç‹›‘’‚…–",
        "≥¡”¥¢‰¶\\{}≠¿`°˝É√‡˜ÜˆŒ∏˚^’◊∑∆∫¯˘¬ºﬂØÆ•⁄≠Ç«»“”„·—",
    ),
    "is": (
        "<1234567890ö-qwertyuiopð'+asdfghjklæ´°zxcvbnm,.þ",
        ">!\"#$%&/()=Ö_QWERTYUIOPÐ?*ASDFGHJKLÆ´¨ZXCVBNM;:Þ",
        "|¡@™¢‰^{[]}\\–@∑€®°¥¨ıˆπ„~`åß∂ƒ©|∆¬…œ^øΩ~ç√∫˜µ≤≥’",
        "   £€∞⁄÷{}≈≠—¶§¿ •  ªº∏“·±Å˙˚¯˘¸˝˛ˇŒ‘Ø  Ç◊   «»”",
    ),
    "pl": (
        "`1234567890-=qwertyuiop[]\\asdfghjkl;'§zxcvbnm,./",
        "~!@#$%^&*()_+QWERTYUIOP{}|ASDFGHJKL:\"£ZXCVBNM<>?",
        "`Ń™€ßį§¶•Ľľ–≠Ō∑ę®†ī¨^óĻ„‚«ąś∂ń©ķ∆Żł…ĺ¬żźć√ļńĶ≤≥÷",
        "ŔŕŘ‹›řŖŗ°Š‚—Īő„Ę£śÁŤťÓł”’»ĄŚŽžŪÓÔūŁÚģ¬ŻŹĆ◊űŃųÝýņ",
    ),
    "cz": (
        "\\+ěščřžýáíé='qwertzuiopú)¨asdfghjklů§<yxcvbnm,.-",
        "|1234567890%ˇQWERTZUIOP/(`ASDFGHJKL\"!>YXCVBNM?:_",
        " `@#$~^&*{}°^ ėę€ ż    []¨ąß∂  ‘’ ł;'≤     ‚ <>–",
        " ¬•≠£◊†¶÷«»,- ĖĘ®™Ż    ‹›\"Ą∑∆  “” Ł…~≥  ©√ „ ≤≥—",
    ),
    "cz-qwerty": (
        "\\+ěščřžýáíé='qwertyuiopú)¨asdfghjklů§<zxcvbnm,.-",
        "|1234567890%ˇQWERTYUIOP/(`ASDFGHJKL\"!>ZXCVBNM?:_",
        " `@#$~^&*{}°^ ėę€      []¨ąß∂  ‘’ ł;'≤ż    ‚ <>–",
        " ¬•≠£◊†¶÷«»,- ĖĘ®™     ‹›\"Ą∑∆  “” Ł…~≥Ż ©√ „ ≤≥—",
    ),
    "sk": (
        "\\+ľščťžýáíé='qwertzuiopúäňasdfghjklô§<yxcvbnm,.-",
        "|1234567890%ˇQWERTZUIOP/()ASDFGHJKL\"!>YXCVBNM?:_",
        " `@#$~^&*{}°^ ėę€ ż    []¨ąß∂  ‘’ ł;'≤     ‚ <>–",
        " ¬•≠£◊†¶÷«»,- ĖĘ®™Ż    ‹›\"Ą∑∆  “” Ł…~≥  ©√ „ ≤≥—",
    ),
    "sk-qwerty": (
        "\\+ľščťžýáíé='qwertyuiopúäňasdfghjklô§<zxcvbnm,.-",
        "|1234567890%ˇQWERTYUIOP/()ASDFGHJKL\"!>ZXCVBNM?:_",
        " `@#$~^&*{}°^ ėę€      []¨ąß∂  ‘’ ł;'≤ż    ‚ <>–",
        " ¬•≠£◊†¶÷«»,- ĖĘ®™     ‹›\"Ą∑∆  “” Ł…~≥Ż ©√ „ ≤≥—",
    ),
    "hu": (
        "í123456789öüóqwertzuiopőúűasdfghjkléá0yxcvbnm,.-",
        "Í'\"+!%/=()ÖÜÓQWERTZUIOPŐÚŰASDFGHJKLÉÁ§YXCVBNM?:_",
        "|&™£$‹›{[]}\\≠@ę€¶†ź¨^ŅĻ¨~`ąß∂ń©ķ∆Ż•…^¬«»ć„”~Ķ–;–",
        "ŔŕŘ#$řŖŗ™}°īĪļŁš®śŹ†ťĮłÝýĢĄżŽžŪÕÔ&Ůōˇ•<>©‚’Ųų*÷—",
    ),
    "tr": (
        "<1234567890*-qwertyuıopğü,asdfghjklşi\"zxcvbnmöç.",
        ">!'^+%&/()=?_QWERTYUIOPĞÜ;ASDFGHJKLŞİéZXCVBNMÖÇ:",
        "|>£#$½§{[]}\\|@∑€®†¥üiöπ¨~`æß∂ƒğ^∆¨¬´æ<Ω≈ç√∫~µ≤≥÷",
        "Ÿ·€©‚˚˙‡°Øø—±Œ„‰ÂÊÁÜİÖ∏”’»ÆŞÎÏĞÓÔ ÒÚÆ ÛÙÇ◊ßˆ˜¯˘¿",
    ),
    "ro": (
        "î1234567890-=qwertyuiopăâțasdfghjkl;'șzxcvbnm,./",
        "Î!@#$%^&*()_+QWERTYUIOPĂÂȚASDFGHJKL:\"ȘZXCVBNM<>?",
        "ș¡™£¢∞§¶•ªº–≠œ∑´®†`¨ˆ“π[]\\åß∂ƒ©˙∆˚¬…‘`Ω≈ç√∫˜µ≤≥÷",
        "Ș⁄€‹›«»‡°·‚—±Œ„´‰ˇÁ¨ˆ”∏{}|ÅÍ`Ï˝ÓÔ ÒÚ’~¸˛Ç◊ı˜¥¯˘¿",
    ),
    "ro-std": (
        "\\1234567890-=qwertyuiopăîâasdfghjklșț„zxcvbnm,./",
        "|!@#$%^&*()_+QWERTYUIOPĂÎÂASDFGHJKLȘȚ”ZXCVBNM;:?",
        "`˜ˇˆ˘˚˛`˙´˝¨¸œ∑€®θtyi”π[]\\åßđƒ©˙∆˚ł;'`ƶ≈©√∫nµ<>÷",
        "“⁄€‹›≤≥‡°·‚—±Œ„€‰ΘÁ¨ˆ„§{}|ÅÍĐÏ˝ÓÔ Ł:\"~Ƶ˛©◊ı˜¥«»¿",
    ),
    "hr": (
        "<1234567890'+qwertzuiopšđžasdfghjklčć“yxcvbnm,.-",
        ">!\"#$%&/()=?*QWERTZUIOPŠĐŽASDFGHJKLČĆ”YXCVBNM;:_",
        "`¡™£¢∞§¶•ªº-≠œ∑´®†—¨^øπ[]\\åß∂ƒ© ∆ ¬…^‹Ω≈ç√∫~µ≤≥÷",
        "~⁄@‹›€ı–°·‚_±Œ„‰“‘”’ÉØ∏{}|ÅÍÎÏÌÓÔ ÒæÆ›«»Ç◊Ñˆ¯Èˇ¿",
    ),
    "si": (
        "<1234567890/+qwertyuiopšđžasdfghjklčć“zxcvbnm,.-",
        ">!\"#$%&'()=?*QWERTYUIOPŠĐŽASDFGHJKLČĆ”ZXCVBNM;:_",
        "`¡™£¢∞§¶•ªº-≠œ∑´®†—¨^øπ[]\\åß∂ƒ© ∆ ¬…^‹Ω≈ç√∫~µ≤≥÷",
        "~⁄@‹›€ı–°·‚_±Œ„‰“‘”’ÉØ∏{}|ÅÍÎÏÌÓÔ ÒæÆ›«»Ç◊Ñˆ¯Èˇ¿",
    ),
}
# Keys that wait for the next one: s with Shift, o with Option.
WAITING = {
    "ch": "E12 D12 sE12 oE12 oB06",
    "ch-fr": "E12 D12 sE12 oE12 oB06",
    "de": "E12 B00 sE12 oD07 oB06 soE06",
    "fr": "D11 D13 sD11 oB06 soE01",
    "be": "D11 D13 sD11 oB06 soE01",
    "it": "oE08 oE09 oE12 oD07 oB06",
    "es": "D11 C11 sD11 sC11 oC10",
    "pt": "D12 C11 sD12 sC11 oD12 oC11 soC11",
    "br-abnt2": "D11 C11 sE06 sD11 sC11",
    "gb": "oE00 oD03 oD07 oD08 oB06",
    "us": "oE00 oD03 oD07 oD08 oB06",
    "us-intl": "E00 C11 sE00 sE06 sC11 oE00 oD03 oD07 oD08 oB06",
    "nl": "oE00 oD03 oD07 oD08 oB06",
    "se": "E12 D12 sE12 sD12 oD12",
    "no": "E12 D12 sE12 sD12 oD12",
    "dk": "E12 D12 sE12 sD12 oD12",
    "fi": "E12 D12 sE12 sD12 oD12",
    "is": "C11 B00 sC11 sB00 oD07 oD09 oD13 oB06",
    "pl": "oE00 oD07 oD08",
    "cz": "E12 D13 sE12 oE11 oE12 oD13 soE11 soE12 soD13 soC11",
    "cz-qwerty": "E12 D13 sE12 oE11 oE12 oD13 soE11 soE12 soD13 soC11",
    "sk": "E12 sE12 oE11 oE12 oD13 soE11 soE12 soD13 soC11",
    "sk-qwerty": "E12 sE12 oE11 oE12 oD13 soE11 soE12 soD13 soC11",
    "hu": "oD07 oD08 oB06 oB08 soC11",
    "tr": "sE03 oD11 oD12 oD13 oC10",
    "ro": "oD03 oD06 oD07 oD08 oB06",
    "ro-std": "oE01 oE02 oE03 oE04 oE05 oE06 oE07 oE08 oE09 oE10 oE11 oE12",
    "hr": "oE00 oD03 oD07 oD08 oB06",
    "si": "oE00 oD03 oD07 oD08 oB06",
}
# Latin American is known in part only: what the layout of Windows with the same name and reports about Apple's agree on.
TABLES["es-419"] = (
    " 1234567890'¿qwertyuiop´+}asdfghjklñ{ zxcvbnm,.-",
    " !\"#$%&/()=?¡QWERTYUIOP¨*]ASDFGHJKLÑ[ ZXCVBNM;:_",
    " " * 13 + "@" + " " * 34,
    " " * 48,
)
WAITING["es-419"] = "D11 sD11"
TABLES["at"], WAITING["at"] = TABLES["de"], WAITING["de"]
TABLES["br"], WAITING["br"] = TABLES["us-intl"], WAITING["us-intl"]

# What a waiting accent makes of the next letter: pairs of letter and result.
_GRAVE, _ACUTE, _HAT = "aàeèiìoòuùAÀEÈIÌOÒUÙ", "aáeéiíoóuúAÁEÉIÍOÓUÚ", "aâeêiîoôuûAÂEÊIÎOÔUÛ"
_DOTS, _TILDE = "aäeëiïoöuüyÿAÄEËIÏOÖUÜYŸ", "aãnñoõAÃNÑOÕ"
_USUAL = {"`": _GRAVE, "´": _ACUTE, "^": _HAT, "ˆ": _HAT, "¨": _DOTS, "~": _TILDE, "˜": _TILDE}
_CARON = "cčdďeěnňrřsštťzžCČDĎEĚNŇRŘSŠTŤZŽ"
_CZECH = {"'": "aácćeéiílĺnńoórŕsśuúyýzźAÁCĆEÉIÍLĹNŃOÓRŔSŚUÚYÝZŹ", "ˇ": _CARON + "lľLĽ", "¨": "aäoöuüAÄOÖUÜ", "^": "oôOÔ", "°": "uůUŮ"}
_OWN = {
    "ch": _USUAL | {"´": "aáeéiíoóuúEÉ"},
    "br-abnt2": _USUAL | {"~": "aãnñoõAÃOÕ"},
    "us-intl": _USUAL | {"'": _ACUTE + "cçCÇ", '"': _DOTS},
    "se": _USUAL | {"´": _ACUTE + "yýYÝ"},
    "is": _USUAL | {"´": _ACUTE + "yýYÝ", "°": "aåAÅ"},
    "pt": _USUAL | {"¨": _DOTS.replace("YŸ", "")},
    "pl": {"`": "", "^": "oôOÔ", "¨": "aäoöuüAÄOÖUÜ"},
    "cz": _CZECH,
    "hu": {"¨": "aäoöuüAÄOÖUÜ", "^": "oôOÔ", "~": "oõOÕ", "ˇ": "cčeěnňrřsšzžCČEĚNŇRŘSŠZŽTŤ", "–": "lłLŁ"},
    "hr": _USUAL | {"¨": _DOTS.replace("yÿ", "").replace("YŸ", "")},
    "es-419": _USUAL | {"¨": _DOTS.replace("yÿ", "").replace("YŸ", "")},
}
_OWN |= {"ch-fr": _OWN["ch"], "br": _OWN["us-intl"], "cz-qwerty": _CZECH, "sk": _CZECH, "sk-qwerty": _CZECH, "si": _OWN["hr"]}
# With the space bar an accent stands alone. Three layouts then give the twin of the character that the key shows.
_ALONE = {"us-intl": {"ˆ": "^", "˜": "~"}, "br": {"ˆ": "^", "˜": "~"}, "br-abnt2": {"^": "ˆ", "~": "˜"}}


class Keyboard:
    """The part of iOS that reads reports of a keyboard."""

    def __init__(self, layout):
        self.chars = {(code, mods): char for mods, layer in zip(LAYERS.values(), TABLES[layout], strict=True)
                      for code, char in zip(CODES, layer, strict=True) if char != " "}
        accents = [(CODES[PLACES.index(key[-3:])], LAYERS[key[:-3]]) for key in WAITING[layout].split()]
        self.accents = {key: self.chars.pop(key) for key in accents}
        self.made = {accent: dict(zip(pairs[::2], pairs[1::2], strict=True)) for accent, pairs in _OWN.get(layout, _USUAL).items()}
        self.alone = _ALONE.get(layout, {})
        self.chars |= {(SPACE, 0): " ", (SPACE, SHIFT): " ", (TAB, 0): "\t", (ENTER, 0): "\n", (ENTER, SHIFT): "\n"}
        self.waiting = ""  # an accent, until the next key
        self.sent = 0  # a chat sends the message with Enter; with Shift it only starts a new line
        self.commands = []

    def write(self, text, mods, code):
        """The text in a field after one more key."""
        accent, self.waiting = self.waiting, ""
        if mods & CTRL_CMD:
            self.commands.append((mods, code))
            return text
        if code == BACKSPACE:
            return text if accent else text[:-1]
        self.sent += (code, mods) == (ENTER, 0)
        if (code, mods) in self.accents and not accent:
            self.waiting = self.accents[code, mods]
            return text
        char = self.chars.get((code, mods), "")
        if accent and char == " ":
            return text + self.alone.get(accent, accent)
        return text + (self.made.get(accent, {}).get(char) or accent + char if accent else char)
