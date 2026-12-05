"""
How the game reads each column of its data tables (data/global/excel/*.txt), for modcheck.py's lint rules.

This is the layout of the 1.10 loader: for every table, the columns the game reads and what it does with each.
It was written from the field lists in D2MOO's DATATBLS_Load*Txt functions (D2Common/src/DataTbls/*.cpp,
github.com/ThePhrozenKeep/D2MOO, MIT licence); column names are lower case. A column that isn't listed is one
the game doesn't read (comments, '*eol'). 1.11 to 1.14 read the same layout plus a few columns; 1.09 reads fewer
tables this way (see modcheck_rules.py for what's switched off there).

FIELDS[table][kind] is the table's columns of that kind, joined with '|'. Kinds:

  key        a name other tables refer to this row by (looked up ignoring case, first 31 characters)
  keycode    the same, as a code of up to 4 characters (case matters)
  ><target>  a reference: the cell must name a row of <target> (see TARGETS in modcheck_rules.py)
  ?<parser>  a cell with its own parser (see PARSERS in modcheck.py): ?param, ?cubein, ?cubeout, ?skmode,
             ?composit, ?place
  n1 n2 n4   a whole number stored in 1, 2 or 4 bytes
  bit        a 0/1 flag
  s<N>       text, of which the game keeps N characters
  code       a code of up to 4 characters kept as written (what it refers to, if anything, is in the rules)
  calc       a formula
  str        a key into the string tables (.tbl)
"""

FIELDS: dict[str, dict[str, str]] = {
    "arena": {
        "n4": ("suicide|playerkill|playerkillpercent|monsterkill|playerdeath|playerdeathpercent|monsterdeath"),
    },
    "armor": {
        ">hitclass": ("hit class"),
        ">itemstatcost": ("stat1|stat2|stat3"),
        ">itemtypes": ("type|type2"),
        ">sounds": ("dropsound|usesound"),
        ">states": ("state|cstate1|cstate2"),
        "calc": ("len|calc1|calc2|calc3|spelldesccalc"),
        "code": ("alternategfx|normcode|ubercode|ultracode|wclass|2handedwclass|bettergem|tmogtype|"
            "nightmareupgrade|hellupgrade"),
        "keycode": ("code"),
        "n1": ("compactsave|gemapplytype|levelreq|magic lvl|spawnable|rarity|level|mindam|maxdam|2handmindam|"
            "2handmaxdam|minmisdam|maxmisdam|block|absorbs|rangeadder|invwidth|invheight|stackable|"
            "durability|nodurability|missile|component|1or2handed|rarm|larm|torso|legs|rspad|lspad|2handed|"
            "useable|subtype|dropsfxframe|unique|quest|questdiffcheck|transparent|transtbl|lightradius|belt|"
            "autobelt|spellicon|durwarning|qntwarning|hasinv|gemsockets|spelldesc|skipname|charsimin|"
            "charsimax|charsimagicmin|charsimagicmax|charsimagiclvl|gheedmin|gheedmax|gheedmagicmin|"
            "gheedmagicmax|gheedmagiclvl|akaramin|akaramax|akaramagicmin|akaramagicmax|akaramagiclvl|faramin|"
            "faramax|faramagicmin|faramagicmax|faramagiclvl|lysandermin|lysandermax|lysandermagicmin|"
            "lysandermagicmax|lysandermagiclvl|drognanmin|drognanmax|drognanmagicmin|drognanmagicmax|"
            "drognanmagiclvl|hraltimin|hraltimax|hraltimagicmin|hraltimagicmax|hraltimagiclvl|alkormin|"
            "alkormax|alkormagicmin|alkormagicmax|alkormagiclvl|ormusmin|ormusmax|ormusmagicmin|"
            "ormusmagicmax|ormusmagiclvl|elzixmin|elzixmax|elzixmagicmin|elzixmagicmax|elzixmagiclvl|"
            "ashearamin|ashearamax|ashearamagicmin|ashearamagicmax|ashearamagiclvl|cainmin|cainmax|"
            "cainmagicmin|cainmagicmax|cainmagiclvl|halbumin|halbumax|halbumagicmin|halbumagicmax|"
            "halbumagiclvl|jamellamin|jamellamax|jamellamagicmin|jamellamagicmax|jamellamagiclvl|malahmin|"
            "malahmax|malahmagicmin|malahmagicmax|malahmagiclvl|larzukmin|larzukmax|larzukmagicmin|"
            "larzukmagicmax|larzukmagiclvl|drehyamin|drehyamax|drehyamagicmin|drehyamagicmax|drehyamagiclvl|"
            "transmogrify|tmogmin|tmogmax|transform|invtrans|permstoreitem|multibuy|nameable"),
        "n2": ("version|auto prefix|strbonus|dexbonus|reqstr|reqdex|missiletype"),
        "n4": ("gamble cost|minac|maxac|speed|minstack|maxstack|spawnstack|cost|gemoffset|pspell|bitfield1"),
        "s31": ("flippyfile|invfile|uniqueinvfile|setinvfile"),
        "str": ("namestr|spelldescstr"),
    },
    "armtype": {
        "code": ("token"),
        "s31": ("name"),
    },
    "automagic": {
        ">colors": ("transformcolor"),
        ">itemtypes": ("itype1|itype2|itype3|itype4|itype5|itype6|itype7|etype1|etype2|etype3|etype4|etype5"),
        ">playerclass": ("classspecific|class"),
        ">properties": ("mod1code|mod2code|mod3code"),
        "?param": ("mod1param|mod2param|mod3param"),
        "n1": ("spawnable|rare|levelreq|classlevelreq|frequency"),
        "n2": ("version"),
        "n4": ("level|group|divide|multiply|add|maxlevel|mod1min|mod1max|mod2min|mod2max|mod3min|mod3max"),
        "s31": ("name"),
    },
    "automap": {
        "n1": ("style|startsequence|endsequence"),
        "n4": ("cel1|cel2|cel3|cel4"),
        "s15": ("levelname"),
        "s7": ("tilename"),
    },
    "belts": {
        "n1": ("numboxes"),
        "n4": ("box1left|box1right|box1top|box1bottom|box2left|box2right|box2top|box2bottom|box3left|box3right|"
            "box3top|box3bottom|box4left|box4right|box4top|box4bottom|box5left|box5right|box5top|box5bottom|"
            "box6left|box6right|box6top|box6bottom|box7left|box7right|box7top|box7bottom|box8left|box8right|"
            "box8top|box8bottom|box9left|box9right|box9top|box9bottom|box10left|box10right|box10top|"
            "box10bottom|box11left|box11right|box11top|box11bottom|box12left|box12right|box12top|box12bottom|"
            "box13left|box13right|box13top|box13bottom|box14left|box14right|box14top|box14bottom|box15left|"
            "box15right|box15top|box15bottom|box16left|box16right|box16top|box16bottom"),
    },
    "bodylocs": {
        "keycode": ("code"),
    },
    "books": {
        ">skills": ("scrollskill|bookskill"),
        "code": ("scrollspellcode|bookspellcode"),
        "n1": ("spellicon"),
        "n4": ("pspell|basecost|costpercharge"),
        "str": ("name"),
    },
    "charstats": {
        ">bodylocs": ("item1loc|item2loc|item3loc|item4loc|item5loc|item6loc|item7loc|item8loc|item9loc|item10loc"),
        ">skills": ("startskill|skill 1|skill 2|skill 3|skill 4|skill 5|skill 6|skill 7|skill 8|skill 9|skill 10"),
        "code": ("basewclass|item1|item2|item3|item4|item5|item6|item7|item8|item9|item10"),
        "n1": ("str|dex|vit|int|stamina|hpadd|percentstr|percentdex|percentvit|percentint|manaregen|"
            "walkvelocity|runvelocity|rundrain|lifeperlevel|staminaperlevel|manaperlevel|lifepervitality|"
            "staminapervitality|manapermagic|blockfactor|statperlevel|item1count|item2count|item3count|"
            "item4count|item5count|item6count|item7count|item8count|item9count|item10count"),
        "n4": ("tohitfactor"),
        "s15": ("class"),
        "str": ("strallskills|strskilltab1|strskilltab2|strskilltab3|strclassonly"),
    },
    "chartemplate": {
        ">playerclass": ("class"),
        "code": ("item1|item2|item3|item4|item5|item6|item7|item8|item9|item10|item11|item12|item13|item14|item15"),
        "n1": ("act|level|str|dex|vit|int|hitpoints|mana|manaregenbonus|velocity|attackrate|otherrate|item1loc|"
            "item1count|item2loc|item2count|item3loc|item3count|item4loc|item4count|item5loc|item5count|"
            "item6loc|item6count|item7loc|item7count|item8loc|item8count|item9loc|item9count|item10loc|"
            "item10count|item11loc|item11count|item12loc|item12count|item13loc|item13count|item14loc|"
            "item14count|item15loc|item15count"),
        "n4": ("rightskill|skill1|skilllevel1|skill2|skilllevel2|skill3|skilllevel3|skill4|skilllevel4|skill5|"
            "skilllevel5|skill6|skilllevel6|skill7|skilllevel7|skill8|skilllevel8|skill9|skilllevel9"),
        "s29": ("name"),
    },
    "colors": {
        "keycode": ("code"),
    },
    "compcode": {
        "keycode": ("code"),
    },
    "composit": {
        "code": ("token"),
        "s31": ("name"),
    },
    "cubemain": {
        ">playerclass": ("class"),
        ">properties": ("mod 1|mod 2|mod 3|mod 4|mod 5|b mod 1|b mod 2|b mod 3|b mod 4|b mod 5|c mod 1|c mod 2|c mod 3|"
            "c mod 4|c mod 5"),
        "?cubein": ("input 1|input 2|input 3|input 4|input 5|input 6|input 7"),
        "?cubeout": ("output|output b|output c"),
        "n1": ("enabled|ladder|min diff|op|numinputs|lvl|plvl|ilvl|mod 1 chance|mod 2 chance|mod 3 chance|"
            "mod 4 chance|mod 5 chance|b lvl|b plvl|b ilvl|b mod 1 chance|b mod 2 chance|b mod 3 chance|"
            "b mod 4 chance|b mod 5 chance|c lvl|c plvl|c ilvl|c mod 1 chance|c mod 2 chance|c mod 3 chance|"
            "c mod 4 chance|c mod 5 chance"),
        "n2": ("version|mod 1 param|mod 1 min|mod 1 max|mod 2 param|mod 2 min|mod 2 max|mod 3 param|mod 3 min|"
            "mod 3 max|mod 4 param|mod 4 min|mod 4 max|mod 5 param|mod 5 min|mod 5 max|b mod 1 param|"
            "b mod 1 min|b mod 1 max|b mod 2 param|b mod 2 min|b mod 2 max|b mod 3 param|b mod 3 min|"
            "b mod 3 max|b mod 4 param|b mod 4 min|b mod 4 max|b mod 5 param|b mod 5 min|b mod 5 max|"
            "c mod 1 param|c mod 1 min|c mod 1 max|c mod 2 param|c mod 2 min|c mod 2 max|c mod 3 param|"
            "c mod 3 min|c mod 3 max|c mod 4 param|c mod 4 min|c mod 4 max|c mod 5 param|c mod 5 min|"
            "c mod 5 max"),
        "n4": ("param|value"),
    },
    "difficultylevels": {
        "n4": ("resistpenalty|deathexppenalty|ubercodeoddsnormal|ubercodeoddsgood|ultracodeoddsnormal|"
            "ultracodeoddsgood|lifestealdivisor|manastealdivisor|monsterskillbonus|monsterfreezedivisor|"
            "monstercolddivisor|aicursedivisor|uniquedamagebonus|championdamagebonus|"
            "hireablebossdamagepercent|monstercedamagepercent|staticfieldmin|gamblerare|gambleset|"
            "gambleunique|gambleuber|gambleultra"),
    },
    "elemtypes": {
        "keycode": ("code"),
    },
    "events": {
        "key": ("event"),
    },
    "experience": {
        "n4": ("amazon|sorceress|necromancer|paladin|barbarian|druid|assassin|expratio"),
    },
    "gamble": {
        "code": ("code"),
    },
    "gems": {
        ">items": ("code"),
        ">properties": ("weaponmod1code|weaponmod2code|weaponmod3code|helmmod1code|helmmod2code|helmmod3code|"
            "shieldmod1code|shieldmod2code|shieldmod3code"),
        "?param": ("weaponmod1param|weaponmod2param|weaponmod3param|helmmod1param|helmmod2param|helmmod3param|"
            "shieldmod1param|shieldmod2param|shieldmod3param"),
        "n1": ("transform|nummods"),
        "n4": ("weaponmod1min|weaponmod1max|weaponmod2min|weaponmod2max|weaponmod3min|weaponmod3max|helmmod1min|"
            "helmmod1max|helmmod2min|helmmod2max|helmmod3min|helmmod3max|shieldmod1min|shieldmod1max|"
            "shieldmod2min|shieldmod2max|shieldmod3min|shieldmod3max"),
        "s31": ("name"),
        "s5": ("letter"),
    },
    "hiredesc": {
        "keycode": ("code"),
    },
    "hireling": {
        ">hiredesc": ("hiredesc"),
        ">skills": ("skill1|skill2|skill3|skill4|skill5|skill6"),
        "n1": ("mode1|level1|lvlperlvl1|mode2|level2|lvlperlvl2|mode3|level3|lvlperlvl3|mode4|level4|lvlperlvl4|"
            "mode5|level5|lvlperlvl5|mode6|level6|lvlperlvl6"),
        "n2": ("version"),
        "n4": ("id|class|act|difficulty|seller|gold|level|exp/lvl|hp|hp/lvl|defense|def/lvl|str|str/lvl|dex|"
            "dex/lvl|ar|ar/lvl|share|dmg-min|dmg-max|dmg/lvl|resist|resist/lvl|defaultchance|chance1|"
            "chanceperlvl1|chance2|chanceperlvl2|chance3|chanceperlvl3|chance4|chanceperlvl4|chance5|"
            "chanceperlvl5|chance6|chanceperlvl6|head|torso|weapon|shield"),
        "s32": ("namefirst|namelast"),
    },
    "hitclass": {
        "keycode": ("code"),
    },
    "inventory": {
        "n1": ("gridx|gridy|gridboxwidth|gridboxheight|rarmwidth|rarmheight|torsowidth|torsoheight|larmwidth|"
            "larmheight|headwidth|headheight|neckwidth|neckheight|rhandwidth|rhandheight|lhandwidth|"
            "lhandheight|beltwidth|beltheight|feetwidth|feetheight|gloveswidth|glovesheight"),
        "n4": ("invleft|invright|invtop|invbottom|gridleft|gridright|gridtop|gridbottom|rarmleft|rarmright|"
            "rarmtop|rarmbottom|torsoleft|torsoright|torsotop|torsobottom|larmleft|larmright|larmtop|"
            "larmbottom|headleft|headright|headtop|headbottom|neckleft|neckright|necktop|neckbottom|"
            "rhandleft|rhandright|rhandtop|rhandbottom|lhandleft|lhandright|lhandtop|lhandbottom|beltleft|"
            "beltright|belttop|beltbottom|feetleft|feetright|feettop|feetbottom|glovesleft|glovesright|"
            "glovestop|glovesbottom"),
    },
    "itemratio": {
        "n1": ("uber|class specific"),
        "n2": ("version"),
        "n4": ("unique|uniquedivisor|uniquemin|rare|raredivisor|raremin|set|setdivisor|setmin|magic|"
            "magicdivisor|magicmin|hiquality|hiqualitydivisor|normal|normaldivisor"),
    },
    "itemstatcost": {
        ">events": ("itemevent1|itemevent2"),
        ">itemstatcost": ("maxstat|op base|op stat1|op stat2|op stat3"),
        "bit": ("send other|signed|updateanimrate|fmin|damagerelated|itemspecific|direct|fcallback|saved|"
            "csvsigned"),
        "key": ("stat"),
        "n1": ("send bits|send param bits|valshift|save bits|1.09-save bits|encode|csvbits|csvparam|descfunc|"
            "descval|dgrpfunc|dgrpval|keepzero|op|op param"),
        "n2": ("itemeventfunc1|itemeventfunc2|descpriority|dgrp"),
        "n4": ("divide|multiply|add|minaccr|save add|save param bits|1.09-save add|stuff"),
        "str": ("descstrpos|descstrneg|descstr2|dgrpstrpos|dgrpstrneg|dgrpstr2"),
    },
    "itemtypes": {
        ">bodylocs": ("bodyloc1|bodyloc2"),
        ">itemtypes": ("equiv1|equiv2|shoots|quiver"),
        ">playerclass": ("staffmods|class"),
        ">storepage": ("storepage"),
        "keycode": ("code"),
        "n1": ("repair|body|throwable|reload|reequip|autostack|magic|rare|normal|charm|gem|beltable|maxsock1|"
            "maxsock25|maxsock40|treasureclass|rarity|costformula|varinvgfx"),
        "s31": ("invgfx1|invgfx2|invgfx3|invgfx4|invgfx5|invgfx6"),
    },
    "levels": {
        ">monstats": ("mon1|mon2|mon3|mon4|mon5|mon6|mon7|mon8|mon9|mon10|mon11|mon12|mon13|mon14|mon15|mon16|mon17|"
            "mon18|mon19|mon20|mon21|mon22|mon23|mon24|mon25|nmon1|nmon2|nmon3|nmon4|nmon5|nmon6|nmon7|nmon8|"
            "nmon9|nmon10|nmon11|nmon12|nmon13|nmon14|nmon15|nmon16|nmon17|nmon18|nmon19|nmon20|nmon21|"
            "nmon22|nmon23|nmon24|nmon25|umon1|umon2|umon3|umon4|umon5|umon6|umon7|umon8|umon9|umon10|umon11|"
            "umon12|umon13|umon14|umon15|umon16|umon17|umon18|umon19|umon20|umon21|umon22|umon23|umon24|"
            "umon25|cmon1|cmon2|cmon3|cmon4"),
        "n1": ("id|pal|act|teleport|rain|mud|noper|isinside|drawedges|monumin|monumax|monumin(n)|monumax(n)|"
            "monumin(h)|monumax(h)|monwndr|monspcwalk|objgrp0|objgrp1|objgrp2|objgrp3|objgrp4|objgrp5|"
            "objgrp6|objgrp7|objprb0|objprb1|objprb2|objprb3|objprb4|objprb5|objprb6|objprb7|quest|nummon|"
            "rangedspawn|soundenv|waypoint|intensity|red|green|blue"),
        "n2": ("monlvl1|monlvl2|monlvl3|monlvl1ex|monlvl2ex|monlvl3ex|cpct1|cpct2|cpct3|cpct4|camt1|camt2|camt3|"
            "camt4"),
        "n4": ("warpdist|monden|monden(n)|monden(h)|themes|floorfilter|blankscreen|questflag|questflagex|layer|"
            "sizex|sizey|sizex(n)|sizey(n)|sizex(h)|sizey(h)|offsetx|offsety|depend|drlgtype|leveltype|"
            "subtype|subtheme|subwaypoint|subshrine|vis0|vis1|vis2|vis3|vis4|vis5|vis6|vis7|warp0|warp1|"
            "warp2|warp3|warp4|warp5|warp6|warp7|portal|position|savemonsters|losdraw"),
        "s39": ("levelname|levelwarp|entryfile"),
    },
    "lowqualityitems": {
        "s31": ("name"),
    },
    "lvlmaze": {
        "n4": ("level|rooms|rooms(n)|rooms(h)|sizex|sizey|merge"),
    },
    "lvlprest": {
        "n4": ("def|levelid|populate|logicals|outdoors|animate|killedge|fillblanks|sizex|sizey|automap|scan|"
            "pops|poppad|files|dt1mask|expansion"),
        "s59": ("file1|file2|file3|file4|file5|file6"),
    },
    "lvlsub": {
        "n4": ("type|checkall|bordtype|gridsize|dt1mask|prob0|trials0|max0|prob1|trials1|max1|prob2|trials2|"
            "max2|prob3|trials3|max3|prob4|trials4|max4|expansion"),
        "s59": ("file"),
    },
    "lvltypes": {
        "n1": ("act"),
        "n4": ("expansion"),
        "s59": ("file 1|file 2|file 3|file 4|file 5|file 6|file 7|file 8|file 9|file 10|file 11|file 12|file 13|"
            "file 14|file 15|file 16|file 17|file 18|file 19|file 20|file 21|file 22|file 23|file 24|file 25|"
            "file 26|file 27|file 28|file 29|file 30|file 31|file 32"),
    },
    "lvlwarp": {
        "n4": ("id|selectx|selecty|selectdx|selectdy|exitwalkx|exitwalky|offsetx|offsety|litversion|tiles"),
        "s1": ("direction"),
    },
    "magicprefix": {
        ">colors": ("transformcolor"),
        ">itemtypes": ("itype1|itype2|itype3|itype4|itype5|itype6|itype7|etype1|etype2|etype3|etype4|etype5"),
        ">playerclass": ("classspecific|class"),
        ">properties": ("mod1code|mod2code|mod3code"),
        "?param": ("mod1param|mod2param|mod3param"),
        "n1": ("spawnable|rare|levelreq|classlevelreq|frequency"),
        "n2": ("version"),
        "n4": ("level|group|divide|multiply|add|maxlevel|mod1min|mod1max|mod2min|mod2max|mod3min|mod3max"),
        "s31": ("name"),
    },
    "magicsuffix": {
        ">colors": ("transformcolor"),
        ">itemtypes": ("itype1|itype2|itype3|itype4|itype5|itype6|itype7|etype1|etype2|etype3|etype4|etype5"),
        ">playerclass": ("classspecific|class"),
        ">properties": ("mod1code|mod2code|mod3code"),
        "?param": ("mod1param|mod2param|mod3param"),
        "n1": ("spawnable|rare|levelreq|classlevelreq|frequency"),
        "n2": ("version"),
        "n4": ("level|group|divide|multiply|add|maxlevel|mod1min|mod1max|mod2min|mod2max|mod3min|mod3max"),
        "s31": ("name"),
    },
    "misc": {
        ">hitclass": ("hit class"),
        ">itemstatcost": ("stat1|stat2|stat3"),
        ">itemtypes": ("type|type2"),
        ">sounds": ("dropsound|usesound"),
        ">states": ("state|cstate1|cstate2"),
        "calc": ("len|calc1|calc2|calc3|spelldesccalc"),
        "code": ("alternategfx|normcode|ubercode|ultracode|wclass|2handedwclass|bettergem|tmogtype|"
            "nightmareupgrade|hellupgrade"),
        "keycode": ("code"),
        "n1": ("compactsave|gemapplytype|levelreq|magic lvl|spawnable|rarity|level|mindam|maxdam|2handmindam|"
            "2handmaxdam|minmisdam|maxmisdam|block|absorbs|rangeadder|invwidth|invheight|stackable|"
            "durability|nodurability|missile|component|1or2handed|rarm|larm|torso|legs|rspad|lspad|2handed|"
            "useable|subtype|dropsfxframe|unique|quest|questdiffcheck|transparent|transtbl|lightradius|belt|"
            "autobelt|spellicon|durwarning|qntwarning|hasinv|gemsockets|spelldesc|skipname|charsimin|"
            "charsimax|charsimagicmin|charsimagicmax|charsimagiclvl|gheedmin|gheedmax|gheedmagicmin|"
            "gheedmagicmax|gheedmagiclvl|akaramin|akaramax|akaramagicmin|akaramagicmax|akaramagiclvl|faramin|"
            "faramax|faramagicmin|faramagicmax|faramagiclvl|lysandermin|lysandermax|lysandermagicmin|"
            "lysandermagicmax|lysandermagiclvl|drognanmin|drognanmax|drognanmagicmin|drognanmagicmax|"
            "drognanmagiclvl|hraltimin|hraltimax|hraltimagicmin|hraltimagicmax|hraltimagiclvl|alkormin|"
            "alkormax|alkormagicmin|alkormagicmax|alkormagiclvl|ormusmin|ormusmax|ormusmagicmin|"
            "ormusmagicmax|ormusmagiclvl|elzixmin|elzixmax|elzixmagicmin|elzixmagicmax|elzixmagiclvl|"
            "ashearamin|ashearamax|ashearamagicmin|ashearamagicmax|ashearamagiclvl|cainmin|cainmax|"
            "cainmagicmin|cainmagicmax|cainmagiclvl|halbumin|halbumax|halbumagicmin|halbumagicmax|"
            "halbumagiclvl|jamellamin|jamellamax|jamellamagicmin|jamellamagicmax|jamellamagiclvl|malahmin|"
            "malahmax|malahmagicmin|malahmagicmax|malahmagiclvl|larzukmin|larzukmax|larzukmagicmin|"
            "larzukmagicmax|larzukmagiclvl|drehyamin|drehyamax|drehyamagicmin|drehyamagicmax|drehyamagiclvl|"
            "transmogrify|tmogmin|tmogmax|transform|invtrans|permstoreitem|multibuy|nameable"),
        "n2": ("version|auto prefix|strbonus|dexbonus|reqstr|reqdex|missiletype"),
        "n4": ("gamble cost|minac|maxac|speed|minstack|maxstack|spawnstack|cost|gemoffset|pspell|bitfield1"),
        "s31": ("flippyfile|invfile|uniqueinvfile|setinvfile"),
        "str": ("namestr|spelldescstr"),
    },
    "misscalc": {
        "keycode": ("code"),
    },
    "missiles": {
        ">elemtypes": ("etype"),
        ">missiles": ("explosionmissile|submissile1|submissile2|submissile3|hitsubmissile1|hitsubmissile2|"
            "hitsubmissile3|hitsubmissile4|cltsubmissile1|cltsubmissile2|cltsubmissile3|clthitsubmissile1|"
            "clthitsubmissile2|clthitsubmissile3|clthitsubmissile4"),
        ">overlay": ("progoverlay"),
        ">skills": ("skill"),
        ">sounds": ("travelsound|hitsound|progsound"),
        "bit": ("lastcollide|explosion|pierce|canslow|candestroy|nomultishot|nouniquemod|clientsend|gethit|"
            "softhit|applymastery|returnfire|town|srctown|missileskill|half2hsrc"),
        "calc": ("srvcalc1|cltcalc1|shitcalc1|chitcalc1|dmgcalc1|dmgsympercalc|edmgsympercalc"),
        "key": ("missile"),
        "n1": ("hitclass|knockback|cltsrctown|srcdamage|srcmissdmg|vel|vellev|maxvel|holy|light|flicker|red|"
            "green|blue|initsteps|activate|loopanim|animlen|subloop|substart|substop|collidetype|collidekill|"
            "collidefriend|collision|clientcol|nexthit|nextdelay|size|tohit|alwaysexplode|trans|qty|hitshift|"
            "numdirections|animspeed|localblood"),
        "n2": ("pcltdofunc|pclthitfunc|psrvdofunc|psrvhitfunc|psrvdmgfunc|resultflags|range|levrange|animrate|"
            "xoffset|yoffset|zoffset|accel"),
        "n4": ("param1|param2|param3|param4|param5|cltparam1|cltparam2|cltparam3|cltparam4|cltparam5|shitpar1|"
            "shitpar2|shitpar3|chitpar1|chitpar2|chitpar3|dparam1|dparam2|hitflags|mindamage|minlevdam1|"
            "minlevdam2|minlevdam3|minlevdam4|minlevdam5|maxdamage|maxlevdam1|maxlevdam2|maxlevdam3|"
            "maxlevdam4|maxlevdam5|emin|minelev1|minelev2|minelev3|minelev4|minelev5|emax|maxelev1|maxelev2|"
            "maxelev3|maxelev4|maxelev5|elen|elevlen1|elevlen2|elevlen3|randstart|specialsetup|damagerate"),
        "s64": ("celfile"),
    },
    "monai": {
        "key": ("ai"),
    },
    "monequip": {
        ">bodylocs": ("loc1|loc2|loc3"),
        ">items": ("item1|item2|item3"),
        ">monstats": ("monster"),
        "n1": ("oninit|mod1|mod2|mod3"),
        "n2": ("level"),
    },
    "monitempercent": {
        "n1": ("heartpercent|bodypartpercent|treasureclasspercent|componentpercent"),
    },
    "monlvl": {
        "n4": ("ac|ac(n)|ac(h)|th|th(n)|th(h)|hp|hp(n)|hp(h)|dm|dm(n)|dm(h)|xp|xp(n)|xp(h)|l-ac|l-ac(n)|l-ac(h)|"
            "l-th|l-th(n)|l-th(h)|l-hp|l-hp(n)|l-hp(h)|l-dm|l-dm(n)|l-dm(h)|l-xp|l-xp(n)|l-xp(h)"),
    },
    "monmode": {
        "code": ("token"),
        "keycode": ("code"),
        "n1": ("dt_dir|nu_dir|wl_dir|gh_dir|a1_dir|a2_dir|bl_dir|sc_dir|s1_dir|s2_dir|s3_dir|s4_dir|dd_dir|"
            "kb_dir|sq_dir|rn_dir"),
        "s31": ("name"),
    },
    "monplace": {
        "key": ("code"),
    },
    "monpreset": {
        "?place": ("place"),
        "n1": ("act"),
    },
    "monprop": {
        ">properties": ("prop1|prop2|prop3|prop4|prop5|prop6|prop1 (n)|prop2 (n)|prop3 (n)|prop4 (n)|prop5 (n)|prop6 (n)|"
            "prop1 (h)|prop2 (h)|prop3 (h)|prop4 (h)|prop5 (h)|prop6 (h)"),
        "key": ("id"),
        "n1": ("chance1|chance2|chance3|chance4|chance5|chance6|chance1 (n)|chance2 (n)|chance3 (n)|chance4 (n)|"
            "chance5 (n)|chance6 (n)|chance1 (h)|chance2 (h)|chance3 (h)|chance4 (h)|chance5 (h)|chance6 (h)"),
        "n4": ("par1|min1|max1|par2|min2|max2|par3|min3|max3|par4|min4|max4|par5|min5|max5|par6|min6|max6|"
            "par1 (n)|min1 (n)|max1 (n)|par2 (n)|min2 (n)|max2 (n)|par3 (n)|min3 (n)|max3 (n)|par4 (n)|"
            "min4 (n)|max4 (n)|par5 (n)|min5 (n)|max5 (n)|par6 (n)|min6 (n)|max6 (n)|par1 (h)|min1 (h)|"
            "max1 (h)|par2 (h)|min2 (h)|max2 (h)|par3 (h)|min3 (h)|max3 (h)|par4 (h)|min4 (h)|max4 (h)|"
            "par5 (h)|min5 (h)|max5 (h)|par6 (h)|min6 (h)|max6 (h)"),
    },
    "monseq": {
        ">monmode": ("mode"),
        "key": ("sequence"),
        "n1": ("frame|dir|event"),
    },
    "monsounds": {
        ">monmode": ("cvtmo1|cvtmo2|cvtmo3|cvttgt1|cvttgt2|cvttgt3"),
        ">skills": ("cvtsk1|cvtsk2|cvtsk3"),
        ">sounds": ("attack1|attack2|weapon1|weapon2|hitsound|deathsound|skill1|skill2|skill3|skill4|footstep|"
            "footsteplayer|neutral|init|taunt|flee"),
        "key": ("id"),
        "n4": ("att1del|att1prb|att2del|att2prb|wea1del|wea1vol|wea2del|wea2vol|hitdelay|deadelay|fscnt|fsoff|"
            "fsprb|neutime"),
    },
    "monstats": {
        ">elemtypes": ("el1type|el2type|el3type"),
        ">missiles": ("missa1|missa2|misss1|misss2|misss3|misss4|missc|misssq"),
        ">monai": ("ai"),
        ">monmode": ("spawnmode|el1mode|el2mode|el3mode"),
        ">monprop": ("monprop"),
        ">monsounds": ("monsound|umonsound"),
        ">monstats": ("baseid|nextinclass|spawn|minion1|minion2"),
        ">monstats2": ("monstatsex"),
        ">montype": ("montype"),
        ">skills": ("skilldamage|skill1|skill2|skill3|skill4|skill5|skill6|skill7|skill8"),
        ">treasureclassex": ("treasureclass1|treasureclass2|treasureclass3|treasureclass4|treasureclass1(n)|treasureclass2(n)|"
            "treasureclass3(n)|treasureclass4(n)|treasureclass1(h)|treasureclass2(h)|treasureclass3(h)|"
            "treasureclass4(h)"),
        "?skmode": ("sk1mode|sk2mode|sk3mode|sk4mode|sk5mode|sk6mode|sk7mode|sk8mode"),
        "bit": ("enabled|rangedtype|placespawn|isspawn|ismelee|noratio|setboss|bossxfer|boss|primeevil|opendoors|"
            "npc|interact|inventory|intown|lundead|hundead|demon|flying|killable|switchai|noaura|nomultishot|"
            "nevercount|petignore|deathdmg|genericspawn|zoo|noshldblock"),
        "code": ("code"),
        "key": ("id"),
        "n1": ("translvl|spawnx|spawny|partymin|partymax|rarity|mingrp|maxgrp|sparsepopulate|align|tcquestid|"
            "tcquestcp|threat|aidel|aidel(n)|aidel(h)|aidist|aidist(n)|aidist(h)|drain|drain(n)|drain(h)|"
            "toblock|toblock(n)|toblock(h)|crit|el1pct|el1pct(n)|el1pct(h)|el2pct|el2pct(n)|el2pct(h)|el3pct|"
            "el3pct(n)|el3pct(h)|coldeffect|coldeffect(n)|coldeffect(h)|sk1lvl|sk2lvl|sk3lvl|sk4lvl|sk5lvl|"
            "sk6lvl|sk7lvl|sk8lvl|splenddeath|splgetmodechart|splendgeneric|splclientend"),
        "n2": ("velocity|run|aip1|aip1(n)|aip1(h)|aip2|aip2(n)|aip2(h)|aip3|aip3(n)|aip3(h)|aip4|aip4(n)|"
            "aip4(h)|aip5|aip5(n)|aip5(h)|aip6|aip6(n)|aip6(h)|aip7|aip7(n)|aip7(h)|aip8|aip8(n)|aip8(h)|"
            "level|level(n)|level(h)|minhp|minhp(n)|minhp(h)|maxhp|maxhp(n)|maxhp(h)|ac|ac(n)|ac(h)|exp|"
            "exp(n)|exp(h)|a1th|a1th(n)|a1th(h)|a1mind|a1mind(n)|a1mind(h)|a1maxd|a1maxd(n)|a1maxd(h)|a2th|"
            "a2th(n)|a2th(h)|a2mind|a2mind(n)|a2mind(h)|a2maxd|a2maxd(n)|a2maxd(h)|s1th|s1th(n)|s1th(h)|"
            "s1mind|s1mind(n)|s1mind(h)|s1maxd|s1maxd(n)|s1maxd(h)|el1mind|el1mind(n)|el1mind(h)|el1maxd|"
            "el1maxd(n)|el1maxd(h)|el1dur|el1dur(n)|el1dur(h)|el2mind|el2mind(n)|el2mind(h)|el2maxd|"
            "el2maxd(n)|el2maxd(h)|el2dur|el2dur(n)|el2dur(h)|el3mind|el3mind(n)|el3mind(h)|el3maxd|"
            "el3maxd(n)|el3maxd(h)|el3dur|el3dur(n)|el3dur(h)|resdm|resdm(n)|resdm(h)|resma|resma(n)|"
            "resma(h)|resfi|resfi(n)|resfi(h)|resli|resli(n)|resli(h)|resco|resco(n)|resco(h)|respo|respo(n)|"
            "respo(h)"),
        "n4": ("sendskills|damageregen"),
        "str": ("namestr|descstr"),
    },
    "monstats2": {
        ">monmode": ("resurrectmode"),
        ">skills": ("resurrectskill"),
        "?composit": ("hdv|trv|lgv|rav|lav|rhv|lhv|shv|s1v|s2v|s3v|s4v|s5v|s6v|s7v|s8v"),
        "bit": ("hd|tr|lg|ra|la|rh|lh|sh|s1|s2|s3|s4|s5|s6|s7|s8|mdt|mnu|mwl|mgh|ma1|ma2|mbl|msc|ms1|ms2|ms3|ms4|"
            "mdd|mkb|msq|mrn|a1mv|a2mv|scmv|s1mv|s2mv|s3mv|s4mv|nogfxhittest|nomap|noovly|issel|alsel|nosel|"
            "shiftsel|corpsesel|revive|isatt|large|small|soft|critter|inert|objcol|deadcol|unflatdead|shadow|"
            "nouniqueshift|compositedeath"),
        "code": ("basew|heart|bodypart"),
        "key": ("id"),
        "n1": ("height|overlayheight|pixheight|sizex|sizey|spawncol|meleerng|hitclass|totalpieces|ddt|dnu|dwl|"
            "dgh|da1|da2|dbl|dsc|ds1|ds2|ds3|ds4|ddd|dkb|dsq|drn|restore|localblood|bleed|light|light-r|"
            "light-g|light-b|utrans|utrans(n)|utrans(h)|infernolen|infernoanim|infernorollback"),
        "n2": ("httop|htleft|htwidth|htheight"),
        "n4": ("automapcel"),
    },
    "montype": {
        ">montype": ("equiv1|equiv2|equiv3"),
        "key": ("type"),
        "str": ("strsing|strplur"),
    },
    "monumod": {
        ">montype": ("exclude1|exclude2"),
        "key": ("uniquemod"),
        "n1": ("enabled|xfer|champion|fpick"),
        "n2": ("version|cpick|cpick (n)|cpick (h)|upick|upick (n)|upick (h)"),
        "n4": ("constants"),
    },
    "npc": {
        ">monstats": ("npc"),
        "n4": ("sell mult|buy mult|rep mult|questflag a|questflag b|questflag c|questsellmult a|questsellmult b|"
            "questsellmult c|questbuymult a|questbuymult b|questbuymult c|questrepmult a|questrepmult b|"
            "questrepmult c|max buy|max buy (n)|max buy (h)"),
    },
    "objects": {
        "n1": ("spawnmax|selectable0|selectable1|selectable2|selectable3|selectable4|selectable5|selectable6|"
            "selectable7|trapprob|cycleanim0|cycleanim1|cycleanim2|cycleanim3|cycleanim4|cycleanim5|"
            "cycleanim6|cycleanim7|lit0|lit1|lit2|lit3|lit4|lit5|lit6|lit7|blockslight0|blockslight1|"
            "blockslight2|blockslight3|blockslight4|blockslight5|blockslight6|blockslight7|hascollision0|"
            "hascollision1|hascollision2|hascollision3|hascollision4|hascollision5|hascollision6|"
            "hascollision7|isattackable0|start0|start1|start2|start3|start4|start5|start6|start7|orderflag0|"
            "orderflag1|orderflag2|orderflag3|orderflag4|orderflag5|orderflag6|orderflag7|enveffect|isdoor|"
            "blocksvis|orientation|trans|preoperate|mode0|mode1|mode2|mode3|mode4|mode5|mode6|mode7|draw|hd|"
            "tr|lg|ra|la|rh|lh|sh|s1|s2|s3|s4|s5|s6|s7|s8|totalpieces|xspace|yspace|red|green|blue|subclass|"
            "monsterok|operaterange|shrinefunction|act|restore|restorevirgins|lockable|gore|sync|beta|ntgtfx|"
            "ntgtfy|ntgtbx|ntgtby|damage|collisionsubst|operatefn|populatefn|clientfn|initfn|overlay|"
            "blockmissile|drawunder|openwarp"),
        "n2": ("framedelta0|framedelta1|framedelta2|framedelta3|framedelta4|framedelta5|framedelta6|framedelta7"),
        "n4": ("sizex|sizey|framecnt0|framecnt1|framecnt2|framecnt3|framecnt4|framecnt5|framecnt6|framecnt7|"
            "xoffset|yoffset|nameoffset|parm0|parm1|parm2|parm3|parm4|parm5|parm6|parm7|left|top|width|"
            "height|automap"),
        "s2": ("token"),
        "s63": ("name"),
    },
    "objgroup": {
        "n1": ("density0|prob0|density1|prob1|density2|prob2|density3|prob3|density4|prob4|density5|prob5|"
            "density6|prob6|density7|prob7|shrines|wells"),
        "n4": ("id0|id1|id2|id3|id4|id5|id6|id7"),
    },
    "objmode": {
        "code": ("token"),
        "s31": ("name"),
    },
    "objtype": {
        "code": ("token"),
        "s31": ("name"),
    },
    "overlay": {
        "key": ("overlay"),
        "n1": ("predraw|dir|open|beta|trans|red|green|blue|numdirections|localblood"),
        "n2": ("version"),
        "n4": ("frames|1ofn|xoffset|yoffset|height1|height2|height3|height4|animrate|loopwaittime|initradius|"
            "radius"),
        "s64": ("filename"),
    },
    "pettype": {
        "bit": ("warp|range|partysend|unsummon|automap|drawhp"),
        "key": ("pet type"),
        "n1": ("icontype"),
        "n2": ("group|basemax|mclass1|mclass2|mclass3|mclass4"),
        "s32": ("baseicon|micon1|micon2|micon3|micon4"),
        "str": ("name"),
    },
    "playerclass": {
        "keycode": ("code"),
    },
    "plrmode": {
        "code": ("token"),
        "keycode": ("code"),
        "s31": ("name"),
    },
    "plrtype": {
        "code": ("token"),
        "s31": ("name"),
    },
    "properties": {
        ">itemstatcost": ("stat1|stat2|stat3|stat4|stat5|stat6|stat7"),
        "key": ("code"),
        "n1": ("set1|func1|set2|func2|set3|func3|set4|func4|set5|func5|set6|func6|set7|func7"),
        "n2": ("val1|val2|val3|val4|val5|val6|val7"),
    },
    "qualityitems": {
        ">properties": ("mod1code|mod2code"),
        "n1": ("nummods|armor|weapon|shield|scepter|wand|staff|bow|boots|gloves|belt"),
        "n4": ("mod1param|mod1min|mod1max|mod2param|mod2min|mod2max"),
        "s31": ("effect1|effect2"),
    },
    "rareprefix": {
        ">itemtypes": ("itype1|itype2|itype3|itype4|itype5|itype6|itype7|etype1|etype2|etype3|etype4"),
        "n2": ("version"),
        "s31": ("name"),
    },
    "raresuffix": {
        ">itemtypes": ("itype1|itype2|itype3|itype4|itype5|itype6|itype7|etype1|etype2|etype3|etype4"),
        "n2": ("version"),
        "s31": ("name"),
    },
    "runes": {
        ">items": ("rune1|rune2|rune3|rune4|rune5|rune6"),
        ">itemtypes": ("itype1|itype2|itype3|itype4|itype5|itype6|etype1|etype2|etype3"),
        ">properties": ("t1code1|t1code2|t1code3|t1code4|t1code5|t1code6|t1code7"),
        "?param": ("t1param1|t1param2|t1param3|t1param4|t1param5|t1param6|t1param7"),
        "n1": ("complete|server"),
        "n4": ("t1min1|t1max1|t1min2|t1max2|t1min3|t1max3|t1min4|t1max4|t1min5|t1max5|t1min6|t1max6|t1min7|"
            "t1max7"),
        "s63": ("name|rune name"),
    },
    "setitems": {
        ">colors": ("chrtransform|invtransform"),
        ">properties": ("prop1|prop2|prop3|prop4|prop5|prop6|prop7|prop8|prop9|aprop1a|aprop1b|aprop2a|aprop2b|aprop3a|"
            "aprop3b|aprop4a|aprop4b|aprop5a|aprop5b"),
        ">sets": ("set"),
        ">sounds": ("dropsound|usesound"),
        "?param": ("par1|par2|par3|par4|par5|par6|par7|par8|par9|apar1a|apar1b|apar2a|apar2b|apar3a|apar3b|apar4a|"
            "apar4b|apar5a|apar5b"),
        "code": ("item"),
        "n1": ("dropsfxframe|add func"),
        "n2": ("lvl|lvl req"),
        "n4": ("rarity|cost mult|cost add|min1|max1|min2|max2|min3|max3|min4|max4|min5|max5|min6|max6|min7|max7|"
            "min8|max8|min9|max9|amin1a|amax1a|amin1b|amax1b|amin2a|amax2a|amin2b|amax2b|amin3a|amax3a|"
            "amin3b|amax3b|amin4a|amax4a|amin4b|amax4b|amin5a|amax5a|amin5b|amax5b"),
        "s31": ("index|flippyfile|invfile"),
    },
    "sets": {
        ">properties": ("pcode2a|pcode2b|pcode3a|pcode3b|pcode4a|pcode4b|pcode5a|pcode5b|fcode1|fcode2|fcode3|fcode4|"
            "fcode5|fcode6|fcode7|fcode8"),
        "?param": ("pparam2a|pparam2b|pparam3a|pparam3b|pparam4a|pparam4b|pparam5a|pparam5b|fparam1|fparam2|fparam3|"
            "fparam4|fparam5|fparam6|fparam7|fparam8"),
        "key": ("index"),
        "n2": ("version"),
        "n4": ("pmin2a|pmax2a|pmin2b|pmax2b|pmin3a|pmax3a|pmin3b|pmax3b|pmin4a|pmax4a|pmin4b|pmax4b|pmin5a|"
            "pmax5a|pmin5b|pmax5b|fmin1|fmax1|fmin2|fmax2|fmin3|fmax3|fmin4|fmax4|fmin5|fmax5|fmin6|fmax6|"
            "fmin7|fmax7|fmin8|fmax8"),
        "str": ("name"),
    },
    "shrines": {
        "n1": ("code|reset time in minutes|rarity|effectclass"),
        "n4": ("arg0|arg1|duration in frames|levelmin"),
        "s127": ("niftyphrase"),
        "s31": ("view name"),
    },
    "skillcalc": {
        "keycode": ("code"),
    },
    "skilldesc": {
        ">elemtypes": ("p1dmelem|p2dmelem|p3dmelem"),
        ">missiles": ("descmissile1|descmissile2|descmissile3"),
        "calc": ("ddam calc1|ddam calc2|p1dmmin|p1dmmax|p2dmmin|p2dmmax|p3dmmin|p3dmmax|desccalca1|desccalcb1|"
            "desccalca2|desccalcb2|desccalca3|desccalcb3|desccalca4|desccalcb4|desccalca5|desccalcb5|"
            "desccalca6|desccalcb6|dsc2calca1|dsc2calcb1|dsc2calca2|dsc2calcb2|dsc2calca3|dsc2calcb3|"
            "dsc2calca4|dsc2calcb4|dsc3calca1|dsc3calcb1|dsc3calca2|dsc3calcb2|dsc3calca3|dsc3calcb3|"
            "dsc3calca4|dsc3calcb4|dsc3calca5|dsc3calcb5|dsc3calca6|dsc3calcb6|dsc3calca7|dsc3calcb7"),
        "key": ("skilldesc"),
        "n1": ("skillpage|skillrow|skillcolumn|listrow|listpool|iconcel|descline1|descline2|descline3|descline4|"
            "descline5|descline6|dsc2line1|dsc2line2|dsc2line3|dsc2line4|dsc3line1|dsc3line2|dsc3line3|"
            "dsc3line4|dsc3line5|dsc3line6|dsc3line7"),
        "n2": ("descdam|descatt"),
        "str": ("str name|str short|str long|str alt|str mana|desctexta1|desctextb1|desctexta2|desctextb2|"
            "desctexta3|desctextb3|desctexta4|desctextb4|desctexta5|desctextb5|desctexta6|desctextb6|"
            "dsc2texta1|dsc2textb1|dsc2texta2|dsc2textb2|dsc2texta3|dsc2textb3|dsc2texta4|dsc2textb4|"
            "dsc3texta1|dsc3textb1|dsc3texta2|dsc3textb2|dsc3texta3|dsc3textb3|dsc3texta4|dsc3textb4|"
            "dsc3texta5|dsc3textb5|dsc3texta6|dsc3textb6|dsc3texta7|dsc3textb7"),
    },
    "skills": {
        ">elemtypes": ("etype"),
        ">events": ("auraevent1|auraevent2|auraevent3|auratgtevent|passiveevent"),
        ">itemstatcost": ("aurastat1|aurastat2|aurastat3|aurastat4|aurastat5|aurastat6|passivestat1|passivestat2|"
            "passivestat3|passivestat4|passivestat5"),
        ">itemtypes": ("passiveitype|itypea1|itypea2|itypea3|etypea1|etypea2|itypeb1|itypeb2|itypeb3|etypeb1|etypeb2"),
        ">missiles": ("srvmissile|srvmissilea|srvmissileb|srvmissilec|cltmissile|cltmissilea|cltmissileb|cltmissilec|"
            "cltmissiled"),
        ">monmode": ("summode|monanim"),
        ">monstats": ("summon"),
        ">overlay": ("srvoverlay|sumoverlay|tgtoverlay|castoverlay|cltoverlaya|cltoverlayb|prgoverlay|itemcastoverlay"),
        ">pettype": ("pettype"),
        ">playerclass": ("charclass"),
        ">plrmode": ("anim|seqtrans"),
        ">skilldesc": ("skilldesc"),
        ">skillrange": ("range"),
        ">skills": ("sumskill1|sumskill2|sumskill3|sumskill4|sumskill5|reqskill1|reqskill2|reqskill3"),
        ">sounds": ("stsound|stsoundclass|dosound|dosound a|dosound b|tgtsound|prgsound|itemcastsound"),
        ">states": ("aurastate|auratargetstate|passivestate|state1|state2|state3"),
        "bit": ("lob|decquant|immediate|stsuccessonly|stsounddelay|weaponsnd|warp|progressive|finishing|prgstack|"
            "intown|kick|passive|aura|periodic|general|scroll|itemtgtdo|itemcheckstart|itemcltcheckstart|"
            "ingame|noammo|enhanceable|durability|useattackrate|targetableonly|searchenemyxy|searchenemynear|"
            "searchopenxy|targetcorpse|targetpet|targetally|targetitem|attacknomana|leftskill|interrupt|"
            "tgtplacecheck|repeat|usemanaondo"),
        "calc": ("prgcalc1|prgcalc2|prgcalc3|auralencalc|aurarangecalc|aurastatcalc1|aurastatcalc2|aurastatcalc3|"
            "aurastatcalc4|aurastatcalc5|aurastatcalc6|passivecalc1|passivecalc2|passivecalc3|passivecalc4|"
            "passivecalc5|petmax|sumsk1calc|sumsk2calc|sumsk3calc|sumsk4calc|sumsk5calc|cltcalc1|cltcalc2|"
            "cltcalc3|perdelay|skpoints|delay|calc1|calc2|calc3|calc4|tohitcalc|dmgsympercalc|edmgsympercalc|"
            "elensympercalc"),
        "key": ("skill"),
        "n1": ("prgdam|seqnum|seqinput|weapsel|itemtarget|lineofsight|attackrank|selectproc|hitshift|srcdam|"
            "restrict|aitype"),
        "n2": ("srvstfunc|srvdofunc|srvprgfunc1|srvprgfunc2|srvprgfunc3|auraeventfunc1|auraeventfunc2|"
            "auraeventfunc3|auratgteventfunc|passiveeventfunc|sumumod|cltstfunc|cltdofunc|cltprgfunc1|"
            "cltprgfunc2|cltprgfunc3|maxlvl|resultflags|itemeffect|itemclteffect|reqlevel|reqstr|reqdex|"
            "reqint|reqvit|startmana|minmana|manashift|mana|lvlmana|aibonus"),
        "n4": ("aurafilter|hitflags|hitclass|param1|param2|param3|param4|param5|param6|param7|param8|tohit|"
            "levtohit|mindam|minlevdam1|minlevdam2|minlevdam3|minlevdam4|minlevdam5|maxdam|maxlevdam1|"
            "maxlevdam2|maxlevdam3|maxlevdam4|maxlevdam5|emin|eminlev1|eminlev2|eminlev3|eminlev4|eminlev5|"
            "emax|emaxlev1|emaxlev2|emaxlev3|emaxlev4|emaxlev5|elen|elevlen1|elevlen2|elevlen3|cost mult|"
            "cost add"),
    },
    "sounds": {
        "key": ("sound"),
    },
    "states": {
        ">colors": ("itemtrans"),
        ">events": ("cltevent"),
        ">itemstatcost": ("stat"),
        ">itemtypes": ("itemtype"),
        ">missiles": ("missile"),
        ">overlay": ("overlay1|overlay2|overlay3|overlay4|pgsvoverlay|castoverlay|removerlay"),
        ">skills": ("skill"),
        ">sounds": ("onsound|offsound"),
        "bit": ("nosend|hide|transform|aura|pgsv|active|remhit|damblue|damred|attblue|attred|curse|curable|"
            "plrstaydeath|monstaydeath|bossstaydeath|disguise|bossinv|meleeonly|restrict|blue|armblue|rfblue|"
            "rcblue|rlblue|rpblue|stambarblue|armred|rfred|rcred|rlred|rpred|exp|shatter|life|udead|green|"
            "nooverlays|notondead|noclear"),
        "key": ("state"),
        "n1": ("colorpri|colorshift|light-r|light-g|light-b|gfxtype"),
        "n2": ("group|setfunc|remfunc|gfxclass|clteventfunc|cltactivefunc|srvactivefunc"),
    },
    "storepage": {
        "keycode": ("code"),
    },
    "superuniques": {
        ">monsounds": ("monsound"),
        ">monstats": ("class"),
        ">treasureclassex": ("tc|tc(n)|tc(h)"),
        "key": ("superunique"),
        "n1": ("autopos|eclass|stacks|replaceable|utrans|utrans(n)|utrans(h)"),
        "n4": ("hcidx|mod1|mod2|mod3|mingrp|maxgrp"),
        "str": ("name"),
    },
    "treasureclassex": {
        "n2": ("group|level|unique|set|rare|magic"),
        "n4": ("picks|nodrop|prob1|prob2|prob3|prob4|prob5|prob6|prob7|prob8|prob9|prob10"),
        "s32": ("treasure class"),
        "s64": ("item1|item2|item3|item4|item5|item6|item7|item8|item9|item10"),
    },
    "uniqueappellation": {
        "str": ("name"),
    },
    "uniqueitems": {
        ">colors": ("chrtransform|invtransform"),
        ">properties": ("prop1|prop2|prop3|prop4|prop5|prop6|prop7|prop8|prop9|prop10|prop11|prop12"),
        ">sounds": ("dropsound|usesound"),
        "?param": ("par1|par2|par3|par4|par5|par6|par7|par8|par9|par10|par11|par12"),
        "bit": ("enabled|ladder|nolimit|carry1"),
        "code": ("code"),
        "n1": ("dropsfxframe"),
        "n2": ("version|rarity|lvl|lvl req"),
        "n4": ("cost mult|cost add|min1|max1|min2|max2|min3|max3|min4|max4|min5|max5|min6|max6|min7|max7|min8|"
            "max8|min9|max9|min10|max10|min11|max11|min12|max12"),
        "s31": ("index|flippyfile|invfile"),
    },
    "uniqueprefix": {
        "str": ("name"),
    },
    "uniquesuffix": {
        "str": ("name"),
    },
    "uniquetitle": {
        "str": ("name"),
    },
    "weapons": {
        ">hitclass": ("hit class"),
        ">itemstatcost": ("stat1|stat2|stat3"),
        ">itemtypes": ("type|type2"),
        ">sounds": ("dropsound|usesound"),
        ">states": ("state|cstate1|cstate2"),
        "calc": ("len|calc1|calc2|calc3|spelldesccalc"),
        "code": ("alternategfx|normcode|ubercode|ultracode|wclass|2handedwclass|bettergem|tmogtype|"
            "nightmareupgrade|hellupgrade"),
        "keycode": ("code"),
        "n1": ("compactsave|gemapplytype|levelreq|magic lvl|spawnable|rarity|level|mindam|maxdam|2handmindam|"
            "2handmaxdam|minmisdam|maxmisdam|block|absorbs|rangeadder|invwidth|invheight|stackable|"
            "durability|nodurability|missile|component|1or2handed|rarm|larm|torso|legs|rspad|lspad|2handed|"
            "useable|subtype|dropsfxframe|unique|quest|questdiffcheck|transparent|transtbl|lightradius|belt|"
            "autobelt|spellicon|durwarning|qntwarning|hasinv|gemsockets|spelldesc|skipname|charsimin|"
            "charsimax|charsimagicmin|charsimagicmax|charsimagiclvl|gheedmin|gheedmax|gheedmagicmin|"
            "gheedmagicmax|gheedmagiclvl|akaramin|akaramax|akaramagicmin|akaramagicmax|akaramagiclvl|faramin|"
            "faramax|faramagicmin|faramagicmax|faramagiclvl|lysandermin|lysandermax|lysandermagicmin|"
            "lysandermagicmax|lysandermagiclvl|drognanmin|drognanmax|drognanmagicmin|drognanmagicmax|"
            "drognanmagiclvl|hraltimin|hraltimax|hraltimagicmin|hraltimagicmax|hraltimagiclvl|alkormin|"
            "alkormax|alkormagicmin|alkormagicmax|alkormagiclvl|ormusmin|ormusmax|ormusmagicmin|"
            "ormusmagicmax|ormusmagiclvl|elzixmin|elzixmax|elzixmagicmin|elzixmagicmax|elzixmagiclvl|"
            "ashearamin|ashearamax|ashearamagicmin|ashearamagicmax|ashearamagiclvl|cainmin|cainmax|"
            "cainmagicmin|cainmagicmax|cainmagiclvl|halbumin|halbumax|halbumagicmin|halbumagicmax|"
            "halbumagiclvl|jamellamin|jamellamax|jamellamagicmin|jamellamagicmax|jamellamagiclvl|malahmin|"
            "malahmax|malahmagicmin|malahmagicmax|malahmagiclvl|larzukmin|larzukmax|larzukmagicmin|"
            "larzukmagicmax|larzukmagiclvl|drehyamin|drehyamax|drehyamagicmin|drehyamagicmax|drehyamagiclvl|"
            "transmogrify|tmogmin|tmogmax|transform|invtrans|permstoreitem|multibuy|nameable"),
        "n2": ("version|auto prefix|strbonus|dexbonus|reqstr|reqdex|missiletype"),
        "n4": ("gamble cost|minac|maxac|speed|minstack|maxstack|spawnstack|cost|gemoffset|pspell|bitfield1"),
        "s31": ("flippyfile|invfile|uniqueinvfile|setinvfile"),
        "str": ("namestr|spelldescstr"),
    },
}
