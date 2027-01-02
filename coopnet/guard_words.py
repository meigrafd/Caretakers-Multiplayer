"""What guard.py looks for, as tables: letters that look alike, endings of web
addresses, and words of spam and swindle in 15 languages.

Lists are split at '|'. Case, marks, width, look-alikes and doubled letters
do not matter: a list and a message are made plain the same way. In the word
lists a word with "*" behind it stands for all that begin like it.
Words of Chinese, Japanese and Korean are found anywhere, others as words.

The lists are those of our Crimson Desert world chat, word for word: a change is
made in both, or the two judge the same message differently.
"""

ALIKE = (
    # Latin letters with marks, and styled ones (from Unicode's own decompositions).
    ("0", "⁰₀"),
    ("1", "¹₁"),
    ("2", "²₂"),
    ("3", "³₃"),
    ("4", "⁴₄"),
    ("5", "⁵₅"),
    ("6", "⁶₆"),
    ("7", "⁷₇"),
    ("8", "⁸₈"),
    ("9", "⁹₉"),
    ("a", "ªàáâãäåāăąǎǟǡǻȁȃȧᴬᵃḁạảấầẩẫậắằẳẵặₐÅ"),
    ("b", "ᴮᵇḃḅḇℬ"),
    ("c", "çćĉċčᶜḉℂℭⅭⅽꟲ"),
    ("d", "ďᴰᵈḋḍḏḑḓⅅⅆⅮⅾ"),
    ("e", "èéêëēĕėęěȅȇȩᴱᵉḕḗḙḛḝẹẻẽếềểễệₑℯℰⅇ"),
    ("f", "ᶠḟℱꟳ"),
    ("g", "ĝğġģǧǵᴳᵍḡℊ"),
    ("h", "ĥȟʰᴴḣḥḧḩḫẖₕℋℌℍℎ"),
    ("i", "ìíîïĩīĭįİǐȉȋᴵᵢḭḯỉịⁱℐℑℹⅈⅠⅰ"),
    ("j", "ĵǰʲᴶⅉⱼ"),
    ("k", "ķǩᴷᵏḱḳḵₖK"),
    ("l", "ĺļľˡᴸḷḹḻḽₗℒℓⅬⅼ"),
    ("m", "ᴹᵐḿṁṃₘℳⅯⅿ"),
    ("n", "ñńņňǹᴺṅṇṉṋⁿₙℕ"),
    ("o", "ºòóôõöōŏőơǒǫǭȍȏȫȭȯȱᴼᵒṍṏṑṓọỏốồổỗộớờởỡợₒℴ"),
    ("p", "ᴾᵖṕṗₚℙ"),
    ("q", "ℚꟴ𐞥"),
    ("r", "ŕŗřȑȓʳᴿᵣṙṛṝṟℛℜℝ"),
    ("s", "śŝşšſșˢṡṣṥṧṩẛₛ"),
    ("t", "ţťțᵀᵗṫṭṯṱẗₜ"),
    ("u", "ùúûüũūŭůűųưǔǖǘǚǜȕȗᵁᵘᵤṳṵṷṹṻụủứừửữự"),
    ("v", "ᵛᵥṽṿⅤⅴⱽ"),
    ("w", "ŵʷᵂẁẃẅẇẉẘ"),
    ("x", "ˣẋẍₓⅩⅹ"),
    ("y", "ýÿŷȳʸẏẙỳỵỷỹ"),
    ("z", "źżžᶻẑẓẕℤℨ"),
    # Other scripts and phonetic letters, by their look. Lower case where there is one.
    ("a", "аαɑᴀⲁꓮꭺ"), ("b", "вьβʙƅƀᏼꓐЬ"), ("c", "сϲᴄⲥꓚꮯᏟ"), ("d", "ԁđɖᴅꓓᏧðɗ"), ("e", "еєεҽᴇ℮ꓰꭼәǝ"),
    ("f", "ƒꜰꓝϝꞙ"), ("g", "ɡɢԍցꓖᏀ"), ("h", "нһհʜⲏꓧꮋħ"), ("i", "іıιɪӏⲓꓲꭵїίϊɩ"), ("j", "јϳᴊꓙʝ"),
    ("k", "кκᴋⲕꓗꮶқ"), ("l", "łʟⅼƚꓡꮮǀ"), ("m", "мᴍⲙꓟꮇ"), ("n", "ոηɴⲛꓠпŋ"), ("o", "оοσօᴏⲟꓳөøჿ०੦"),
    ("p", "рρᴘⲣꓑꮲþ"), ("q", "ԛզꞯɋ"), ("r", "гʀᴦⲅꓣꭱɾ"), ("s", "ѕꜱꓢꮪʂ"), ("t", "тτᴛⲧꓔꭲŧ"),
    ("u", "υսᴜʋꓴцμ"), ("v", "ѵνᴠⱱꓦꮩ"), ("w", "ԝωᴡѡꓪꮃшա"), ("x", "хχⲭꓫ×"), ("y", "уγүʏⲩꓬᎩў"), ("z", "ᴢⲍꓜꮓʐ"),
    # Alphabets of the "fancy text" pages. Of the Chinese signs only those nobody writes with.
    ("a", "ᗩ卂𐌀ꪖɐㄚ"), ("b", "ᗷ乃𐌁᥇"), ("c", "ᑕ匚𐌂ᥴ¢ċ"), ("d", "ᗪ𐌃ᦔ"), ("e", "ᗴᕮ乇𐌄ꫀɛє"), ("f", "ᖴ𐌅ᠻ"), ("g", "Ꮆᧁɢ"),
    ("h", "ᕼ卄𐋅ꫝ"), ("i", "丨𐌉꠸ɨ"), ("j", "ᒍ꠹"), ("k", "𐌊ᛕҝ"), ("l", "ᒪㄥ𐌋ꪶʟ"), ("m", "ᗰ爪𐌌ꪑɱʍ"), ("n", "ᑎ𐌍ꪀ"), ("o", "ㄖꝊꝋꪮ"),
    ("p", "ᑭ卩𐌐ք"), ("q", "ᑫɊ𐌒ꪇ"), ("r", "ᖇ𐌓᥅"), ("s", "ᔕ丂𐌔ᦓ"), ("t", "ㄒ𐌕ꪻ"), ("u", "ᑌㄩ𐌵ꪊ"), ("v", "ᐯ𐌖ꪜ"), ("w", "ᗯ᭙"),
    ("x", "᙭乂𐌗᥊"), ("y", "𐌙ꪗɏ"),
)
DOTS = "。．｡․·•‧∙⋅●⚫⏺▪・･ꓸ܁۔﹒︒◦○˙⸳⚪⚬🔴🞄🄀"
SLASHES = "／⁄∕⧸╱"
COLONS = "：∶ː꞉︰ꓽ"

# ---- links ----------------------------------------------------------------

# Endings that are no word anybody puts right after a full stop.
END_SURE = ("com|net|org|ru|xyz|icu|cn|tk|ml|ga|cf|gq|ws|рф|ру|ком|c0m|n3t|0rg|uk|gov|edu|ly|"
    "onion|website|webcam|cyou|cfd|sbs|casino|porn|xxx|xin|ltd")
# These somebody does: "that was crazy.lol", "more.info please". Only with more that looks like an address.
END_LOOSE = "info|biz|vip|cc|tv|lol"
# Endings that are words: not when they begin the next sentence ("the shop.Online it is").
END_WORD = ("site|online|shop|store|link|club|gifts|loan|digital|email|finance|wiki|skins|market|exchange|cloud|network|"
    "systems|services|download|host")
# Words people do run into without a blank ("he died.live with it"): only behind a long name, or with more as below.
END_VERB = "live|fun|click|gift|cash|top|win|pro|bet|bond|buzz|rest|quest|monster|tech|group|money|skin|trade|support|center|games"
# Countries and others that are short words somewhere: only with more that looks like an address, or at the very end.
END_LAND = "de|fr|es|pl|br|tr|jp|kr|tw|hk|nl|ch|se|si|la|ca|pt|ar|mx|cz|sk|ua|kz|by|eu|app|dev|page|pw|ai|im|io|su|st|sx|li|lt|lv|ee|fi|dk|gl|gd|re|vn|th|id|ph|sg|au|nz|za|ir|sa|ae|eg|ro|hu|bg|gr|rs|mobi|asia|ninja|guru|uno"
# Words, and endings of files: only with a path behind ("ok.so what", "readme.md").
END_PATH = ("so|is|it|me|my|no|to|in|at|be|us|am|do|ma|mi|il|al|as|one|now|new|best|plus|red|run|help|game|world|team|life|today|build|space|gg|zone|cool|art|cam|pet|land|food|work|works|news|media|social|chat|blog|video|stream|bid|men|date|party|review|science|racing|faith|accountant|country|kim|ink|wtf|ms|vc|gs|tl|nu|ne|co|ac|mn|md|py|sh|ps|zip|mov|rs|cat|name|tel|moe|ong|bar|pub|"
    "promo|codes|code|deals|sale|sales|fyi|studio|agency|company|solutions|consulting|ventures|capital|credit|loans|lease|rent|rentals|fund|financial|tax|insure|partners|holdings|industries|enterprises|"
    "academy|school|university|institute|education|training|courses|degree|college|guide|guides|tips|expert|experts|directory|reviews|report|blue|black|pink|green|gold|global|world|international|earth|"
    "town|city|house|homes|estate|properties|property|land|place|farm|garden|kitchen|cafe|coffee|restaurant|bingo|poker|casino|play|games|toys|hockey|football|golf|tennis|fitness|run|yoga|surf|ski|"
    "photo|photos|photography|pics|pictures|gallery|graphics|design|designs|audio|music|band|film|movie|theater|show|tickets|events|codes|computer|technology|software|engineering|hosting|domains|domain|"
    "express|delivery|direct|supply|supplies|parts|tools|boutique|fashion|clothing|shoes|jewelry|diamonds|watch|beauty|makeup|hair|health|healthcare|dental|clinic|doctor|care|bio|eco|organic|"
    "cards|claims|cheap|bargains|discount|coupons|free|promo|auction|bid|blackfriday|christmas|flowers|auto|autos|cars|car|bike|taxi|limo|vacations|holiday|flights|cruises|tours|travel|hotel|voyage|"
    "vote|voting|voto|forum|foundation|community|family|dating|singles|love|sexy|sex|adult|cam|cams|tube|stream|foo|dad|phd|prof|esq|mba|inc|llc|gmbh|srl|ltda|corp|bank|crypto|dao|nft|eth|"
    "cl|pk|ke|ng|bd|lk|np|uy|ve|ec|bo|cr|gt|hn|ni|py|pe|sv|cu|dz|jo|kw|lb|om|qa|bh|ge|az|kg|uz|tj|ba|hr|mt|cy|ie|ag|cd|cm|ci|sn|gh|tz|ug|zm|zw|mz|na|bw|mg|mu|sc|rw|et|mk|al|md|lu|ad|mc|sm|aero|jobs|post|coop|museum|xn")

# Look like an address and are none.
NO_HOST = "asp net|ado net|vb net|paint net"

# Invites and short links: count whatever their ending, and "discord gg Ab12" without a dot.
SERVICES = ("discord gg|discord com|discordapp com|dsc gg|disboard org|t me|telegram me|telegram dog|bit ly|tinyurl com|goo gl|cutt ly|is gd|v gd|"
    "wa me|rb gy|ow ly|tiny cc|t co|s team|shorturl at|linktr ee|telegra ph|steamcommunity com|steampowered com|youtu be|twitch tv|m me|qr ae|t ly|adf ly|rebrand ly|vk cc|vk com|clck ru")

# These do not end when a sentence does either, or not behind a name this short ("grazie.si", "andiamo.la").
END_WEAK = "si|la|de|ca|pl|es|se|ar|ai|id|re|ro|st|su"

# Two regional letters that are a flag; others side by side are read as letters.
FLAGS = ("ACADAEAFAGAIALAMAOAQARASATAUAWAXAZBABBBDBEBFBGBHBIBJBLBMBNBOBQBRBSBTBVBWBYBZCACCCDCFCGCHCICKCLCMCNCOCPCRCUCVCWCXCYCZDEDGDJDKDMDODZEAECEEEGEHERESETEUFIFJFKFMFOFR"
    "GAGBGDGEGFGGGHGIGLGMGNGPGQGRGSGTGUGWGYHKHMHNHRHTHUICIDIEILIMINIOIQIRISITJEJMJOJPKEKGKHKIKMKNKPKRKWKYKZLALBLCLILKLRLSLTLULVLYMAMCMDMEMFMGMHMKMLMMMNMOMPMQMRMSMTMUMVMWMXMYMZ"
    "NANCNENFNGNINLNONPNRNUNZOMPAPEPFPGPHPKPLPMPNPRPSPTPWPYQARERORSRURWSASBSCSDSESGSHSISJSKSLSMSNSOSRSSSTSVSXSYSZTATCTDTFTGTHTJTKTLTMTNTOTRTTTVTWTZUAUGUMUNUSUYUZVAVCVEVGVIVNVUWFWSXKYEYTZAZMZW")

# "dot", in brackets with any ending, else only before one of END_SPOKEN.
DOT_WORDS = "dot|d0t|punkt|punto|ponto|point|точка|тчк|kropka|nokta|نقطة|نقطه|دوت"
DOT_SIGNS = "ドット|닷|쩜|점|点|點|點點"  # also with no blank around them
END_SPOKEN = "com|net|org|ru|xyz|ком|ру|рф"
# "a dot", "the red dot": what an English "dot" follows when it is no full stop.
NO_DOT_AFTER = "a|the|this|that|my|your|his|her|each|every|one|no|any|red|green|blue|white|black|yellow|little|small|big|tiny|polka|micro|fire|poison|bleed|burn|magic|strong|best|good|nice|stack|stacks|and|or|with|of|is"
END_CYRILLIC = "ком|ру|рф"  # also written with a Latin letter in it
DOT_AT_END = "ponto"  # "neste ponto com certeza"

# ---- swindle --------------------------------------------------------------

KINDS = (
    "Free", "Goods", "FreeGoods",     # "free" and "skins" apart, and as one
    "Give", "Hurry", "Contact", "Away", "Card", "Account", "Money", "Price", "Trade",
    "Crypto", "Profit", "Vote", "Staff", "Support", "Threat", "Mistake", "Login", "Boost", "Phone",
    "Sell", "Handle",               # goods of the game; a name behind a messenger's
)
# A message over the mark is shown folded (MARK_NORMAL, MARK_STRICT in guard.py). Each kind counts once.
POINTS = (1, 1, 3, 3, 1, 1, 2, 2, 3, 1, 1, 2, 2, 2, 4, 3, 1, 3, 3, 2, 3, 3, 1, 1)

# Taken out first: these mean no harm.
HARMLESS = (
    "feel free|free time|free to play|free roam*|free update*|free dlc|free hand*|free space|free slot*|free camera|free look|free aim|set free|break free|free will|free to|for free roam|bug free|lag free|error free|stutter free",
    "gratis update|gratis dlc|kostenloses update|kostenloser dlc|mise a jour gratuite|actualizacion gratuita|aggiornamento gratuito|darmowa aktualizacja|atualizacao gratuita|бесплатное обновление|бесплатный dlc|ücretsiz güncelleme",
    "무료 업데이트|無料アップデート|無料dlc|免费更新|免費更新|تحديث مجاني",
)

# Ways to be written to outside. The short ones are words of their own: only when something is sold.
MESSENGER = "telegram|whatsapp|wechat|viber|телеграм|ватсап"
MESSENGER_SHORT = "tg|dc|ds|discord|wa"
NO_HANDLE = "server|servers|channel|group|groups|please|about|there|their|again|because|anymore|today|tonight|right|crashed|every|everytime|everyone|while|where|which|since|after|before|sometimes|constantly|message|messages|instead|works|working|nitro|invite|or else|would|could|should|these|those"

SWINDLE = (
    # English
    ("Free", "free|fre"),
    ("Goods", "skin|skins|knife skin*|steam key*|game key*|cd key*|keys|vbucks|v bucks|robux|steam wallet|wallet code*|battle pass|nitro|steam games|steam points|loot box*|cash"),
    ("FreeGoods", "free skin*|free steam*|free game key*|free keys|free cd key*|free vbucks|free v bucks|free robux|free nitro|free discord nitro|free gift*|free money|free cash|free bitcoin*|free crypto|free knife skin*|get free item*"),
    ("Sell", "selling|sell silver|sell* gold|buy silver|cheap silver|silver shop|gold shop|for silver"),
    ("Give", "giveaway*|give away skin*|you won a|you won the|you have won|you have been selected|you are the winner|lucky winner|claim your prize|free prize"),
    ("Hurry", "click here|click the link|click link|claim now|claim your*|claim it|hurry up|hurry|limited time|first 10|first 20|first 50|first 100|only today|act now|last chance|check my profile|check my bio|link in my*|link in bio|visit my profile|see my profile|on my profile|open my profile|for everyone who|send me your|i will send you|just send"),
    ("Contact", "add me|dm me|pm me|dm for|pm for|message me|msg me|text me|write me|contact me|hit me up|add my steam|add my friend|add him|add her|contact him|contact this|call me|whatsapp me|telegram me|i will add you|accept my friend*"),
    ("Away", "whatsapp|whats app|telegram|wechat|my discord server|join my discord|join our discord|my telegram|viber|signal app|discord g*"),
    ("Card", "gift card*|giftcard*|steam card*|itunes card*|amazon card*|google play card*|prepaid card*|paysafe*"),
    ("Account", "sell* my account|sell* account*|sell* steam account*|buy* account*|buy* steam account*|wts account*|wtb account*|trade my account|account for sale|accounts for sale|trade accounts|cheap account*|borrow your account|for your account|for your steam account|share your account"),
    ("Money", "paypal|cashapp|cash app|venmo|cheap|cheapest|best price*|low price*|real money|dollars|instant delivery|fast delivery|western union|bank transfer|revolut"),
    ("Trade", "trade offer*|trade link|trade url|trade with me for skin*|send me a trade|send trade|buy gold|sell* gold|gold seller*|cheap gold|gold for sale|buy silver for*|sell* silver for|buy* skins|sell* skins|wts skins|wtb skins|sell* game key*|sell* steam key*|trade skins|i buy your skin*|csgo skin*|cs2 skin*|inventory worth|overpay*"),
    ("Crypto", "bitcoin*|btc|ethereum|usdt|crypto|cryptocurrency|nft|nfts|airdrop*|dogecoin|binance|metamask|seed phrase|token sale|presale"),
    ("Profit", "double your*|invest|investment*|investing|guaranteed profit*|daily profit*|passive income|earn money|make money|earn $*|earn up to|work from home|get rich|100 profit|per day from home|return on investment|sportsbook|online casino|casino bonus|betting tip*|deposit bonus|trading signal*|crypto airdrop*|free airdrop*|airdrop today"),
    ("Vote", "vote for my team|vote for our team|vote my team|vote for my friend*|vote for my clan|vote for me|vote on my team|need your vote|vote for us"),
    ("Staff", "i am steam admin*|i am a steam admin*|i am from steam|i am steam support|i m steam support|i m from steam|i m a steam admin*|i m steam admin|i am a moderator|i am an admin*|i m an admin*|i m a moderator|this is steam support|this is the steam support|steam support here|steam admin*|steam moderator*|official steam support|steam support team|valve employee*|steam employee*|pearl abyss admin*|pearl abyss support team|i work for valve|i work for steam|game master here|this is an official message|official admin*"),
    ("Support", "steam support|support team|customer support"),
    ("Threat", "your account will be*|your account has been*|your account is going to be|your account is suspended|your steam account will*|your steam account has*|your steam account is*|avoid a ban|avoid the ban|to avoid ban|pending ban|you will be banned|you will get banned|vac ban your*|prevent your ban|account suspension"),
    ("Mistake", "accidentally reported*|reported you accidentally|accidentally report*|reported you by mistake|reported your account|i reported you"),
    ("Login", "your password|your login|log in with steam|login with steam|sign in with steam|sign in through steam|steam guard code|verification code|verify your*|confirm your account|scan the qr*|scan this qr*|qr code|your credentials|your email and|steam guard|send me the code|login details|recovery code"),
    ("Boost", "boosting service*|boost service*|power leveling|powerleveling|power levelling|carry service*|boost your account|account boost*|rank boost*|level boost*|paid boost*|professional boost*|paid carry|leveling service*"),

    # Korean
    ("Free", "무료|공짜"),
    ("Goods", "스킨|게임키|스팀키|시디키|월렛|스팀월렛|니트로"),
    ("FreeGoods", "무료스킨|스킨무료|공짜스킨|무료스팀|무료게임키|무료키|무료니트로"),
    ("Give", "무료나눔|당첨되|당첨을축하|경품|무료증정"),
    ("Hurry", "선착순|지금바로|프로필확인|프로필링크|클릭하세요|여기클릭|링크클릭|오늘만|한정수량"),
    ("Contact", "친추주세요|친추하세요|친구추가해|친추하면|디엠주세요|연락주세요|문의주세요|쪽지주세요|문의환영|상담환영"),
    ("Away", "카톡|카카오톡|텔레그램|텔레문의|왓츠앱|오픈채팅|라인문의"),
    ("Card", "기프트카드|문화상품권|문상|구글카드|상품권"),
    ("Account", "계정판매|계정팝니다|계정삽니다|계정구매|계정거래|계정매입|아이디팝니다|아이디판매|본계정팔"),
    ("Money", "최저가|싸게팝|저렴하게|현금거래|입금|계좌이체|즉시지급|페이팔"),
    ("Trade", "골드판매|골드팝니다|골드구매|스킨팝니다|스킨삽니다|스킨판매|스킨교환|키팝니다|거래제안|거래링크|현질대행"),
    ("Crypto", "비트코인|이더리움|암호화폐|가상화폐|코인투자|에어드랍|코인리딩"),
    ("Profit", "수익보장|고수익|투자하|재택알바|재택부업|하루수익|돈버는|원금보장|토토사이트|카지노|바카라|두배로"),
    ("Vote", "투표해주세요|투표부탁|팀에투표|투표해주"),
    ("Staff", "스팀관리자|스팀운영자|저는관리자|운영자입니다|관리자입니다|스팀고객지원팀|스팀직원|밸브직원|펄어비스운영"),
    ("Support", "스팀고객지원|고객센터"),
    ("Threat", "계정이정지|계정이차단|계정정지될|계정이신고|정지됩니다|차단됩니다|정지를피하|계정이곧"),
    ("Mistake", "실수로신고"),
    ("Login", "비밀번호를|인증코드|인증번호|로그인하세요|스팀가드|qr코드|본인인증|계정인증|계정을인증"),
    ("Boost", "대리육성|대리레벨업|레벨업대행|육성대행|대리게임|부스팅|버스기사모집유료|대리작업|쩔팝니다"),

    # Japanese
    ("Free", "無料|タダで|ただで"),
    ("Goods", "スキン|ゲームキー|steamキー|ウォレット|ニトロ"),
    ("FreeGoods", "無料スキン|無料でスキン|スキン無料|スキンを無料|無料steam|無料ゲームキー|無料キー|無料ギフト|無料ニトロ"),
    ("Give", "プレゼント企画|当選しました|当選者|当選おめでとう|無料配布|無料プレゼント"),
    ("Hurry", "先着|今すぐ|プロフィールを見て|プロフのリンク|プロフィールのリンク|クリックして|ここをクリック|本日限り|期間限定"),
    ("Contact", "フレンド追加して|フレンド申請して|dmください|dm下さい|dmして|連絡ください|連絡下さい|メッセージください|追加してください|ご連絡"),
    ("Away", "テレグラム|ワッツアップ|カカオトーク|line追加|ライン追加|lineで連絡|line交換"),
    ("Card", "ギフトカード|ギフト券|プリペイドカード|アマギフ|itunesカード"),
    ("Account", "アカウント販売|アカウント売ります|アカウント買います|アカウント買取|アカウント売買|アカウントを売|アカウントを買|垢売り|垢販売|アカ売り"),
    ("Money", "激安|最安値|格安|現金|銀行振込|ペイパル|即納"),
    ("Trade", "ゴールド販売|ゴールド売ります|ゴールド買います|スキン売ります|スキン買います|スキン販売|スキン交換|トレードリンク|トレードオファー|rmt"),
    ("Crypto", "ビットコイン|仮想通貨|暗号資産|イーサリアム|エアドロップ"),
    ("Profit", "必ず儲かる|簡単に稼|稼げる|副業|投資で|投資し|不労所得|高収入|倍にし|オンラインカジノ|日収|利益保証"),
    ("Vote", "チームに投票|投票してください|投票お願い|投票をお願い"),
    ("Staff", "steam管理者|steamの管理者|steamサポートです|steamのサポートです|スチーム管理者|運営の者|運営です|管理者です|valve社員|steamスタッフ|公式サポートです"),
    ("Support", "steamサポート|サポートセンター"),
    ("Threat", "アカウントが停止|アカウントは停止|アカウントが凍結|アカウントがban|アカウントを停止|banされます|停止されます|凍結されます"),
    ("Mistake", "間違えて通報|誤って通報"),
    ("Login", "パスワードを|認証コード|ログインしてください|steamガード|qrコード|本人確認|アカウント認証|認証して"),
    ("Boost", "代行業者|レベル上げ代行|育成代行|ランク代行|代行します|代行承り|ブースト代行|パワーレベリング"),

    # Russian
    ("Free", "бесплатн*|халява|халявн*|даром"),
    ("Goods", "скин|скины|скинов|скинчик*|ключи|ключей|ключ стим|ключи стим|нитро|кошелек steam|кошелек стим"),
    ("FreeGoods", "бесплатн* скин*|бесплатн* ключ* steam|бесплатн* ключ* стим|бесплатн* ключи|бесплатн* нитро|бесплатн* steam|халявн* скин*|скин* бесплатно|скин* даром|ключи бесплатно"),
    ("Give", "раздача|раздаю|розыгрыш*|ты выиграл*|вы выиграли|поздравляем вы|ваш приз|забери приз"),
    ("Hurry", "жми сюда|жмите|переходи по ссылке|переходите по ссылке|ссылка в профиле|ссылка в описании|смотри профиль|в моем профиле|успей*|торопи*|только сегодня|первым 10|первым 50|первым 100|первые 10|первые 50|первые 100|забирай"),
    ("Contact", "добавь меня|добавляйся|добавляйтесь|добавь в друзья|пиши в лс|пишите в лс|пиши мне|пишите мне|пиши в личку|пишите в личку|напиши мне|в лс|кину в друзья"),
    ("Away", "телеграм*|телеграмм*|телега|в телегу|в тг|ватсап*|вотсап*|whatsapp|вайбер*|мой дискорд"),
    ("Card", "подарочн* карт*|карта стим|карты стим|карта steam|карты steam|гифт карт*|гифткарт*"),
    ("Account", "продам аккаунт*|продаю аккаунт*|куплю аккаунт*|продажа аккаунтов|продам акк|продам акки|продаю акк|куплю акк|покупаю аккаунт*|обмен аккаунт*|аккаунты дешево"),
    ("Money", "дешево|недорого|киви|юмани|сбербанк|перевод на карту|низкие цены|лучшие цены|рублей|руб|предоплат*|оплата на карту"),
    ("Trade", "продам голду|продам золото за|продаю золото за|куплю золото за|продам скин*|куплю скин*|продаю скин*|обмен скин*|трейд ссылк*|ссылка на трейд|ссылку на трейд|трейд оффер|продам ключ*|продаю ключ*|кинь трейд"),
    ("Crypto", "биткоин*|биткойн*|крипта|крипту|криптовалют*|эфириум|юсдт|аирдроп|эирдроп"),
    ("Profit", "заработ*|легкие деньги|быстрые деньги|инвестиц*|инвестируй*|пассивный доход|доход от|удвой*|удвоим|ставки на спорт|казино|вложи*|прибыль каждый день|без вложений"),
    ("Vote", "проголосуй за мо*|проголосуй за наш*|проголосуй за меня*|проголосуйте за мо*|проголосуйте за наш*|проголосуйте за меня*|голосуй за мо*|голосуй за наш*|голосуй за меня*|голосуйте за мо*|голосуйте за наш*|голосуйте за меня*|голосни за мо*|голосни за наш*|голосни за меня*|голос за команду"),
    ("Staff", "я администратор*|я админ steam|я админ стим*|админ стим*|админа стим*|админу стим*|админа steam|админу steam|администратор стим*|администратор steam|админ steam|поддержка steam пишет|это поддержка стим|это поддержка steam|это техподдержка|сотрудник стим*|сотрудник steam|сотрудник valve|модератор steam|модератор стим*|я модератор"),
    ("Support", "поддержка steam|поддержка стим|поддержку steam|поддержку стим|техподдержк*"),
    ("Threat", "ваш аккаунт будет|твой аккаунт будет|ваш аккаунт заблокир*|твой аккаунт заблокир*|ваш аккаунт буд*|аккаунт будет заблокир*|аккаунт будет забан*|чтобы избежать бана|избежать блокировки"),
    ("Mistake", "случайно кинул репорт|случайно тебя*|случайно на тебя*|случайно пожаловал*|случайно отправил жалобу"),
    ("Login", "ваш пароль|твой пароль|свой пароль|код подтверждения|подтвердите аккаунт|подтверди аккаунт|войди через steam|войдите через steam|войди через стим|войдите через стим|авторизуй*|авторизац*|steam guard|стим гард|qr код|логин и пароль"),
    ("Boost", "буст аккаунт*|услуги буста|буст услуг*|прокачка аккаунт*|прокачаю аккаунт|прокачаю ваш*|прокачка за деньги|услуги прокачки|накрутка*|буст за деньги"),

    # Turkish
    ("Free", "ücretsiz|bedava|beleş"),
    ("Goods", "skin|skinler|skinleri|steam kodu|oyun kodu|oyun anahtarı|cüzdan kodu|steam anahtarı"),
    ("FreeGoods", "ücretsiz skin*|bedava skin*|bedava steam*|ücretsiz steam*|bedava oyun kodu|ücretsiz nitro|bedava nitro|bedava vp"),
    ("Give", "çekiliş*|kazandınız|kazandın|ödülünüz*|hediye çekilişi|tebrikler kazan*"),
    ("Hurry", "hemen tıkla*|buraya tıkla*|linke tıkla*|profilime bak*|profilimdeki*|profilimde|acele et*|ilk 10 kişi*|ilk 50 kişi*|ilk 100 kişi*|sadece bugün|son şans|kaçırma*"),
    ("Contact", "beni ekle*|dm at*|dm gel*|dmden yaz*|bana yaz*|mesaj at*|özelden yaz*|ekleyin beni|iletişime geç*|özel mesaj*"),
    ("Away", "whatsapp*|telegram*|discord sunucuma|discord sunucumuz*|wp den|wpden"),
    ("Card", "hediye kart*|steam kart*|gift card*|hediye çeki*"),
    ("Account", "hesap satılık|satılık hesap*|hesap satıyorum|hesap satılır|hesabımı satıyorum|hesap alınır|hesap alıyorum|hesap takas*|steam hesabı satıyorum|ucuz hesap*"),
    ("Money", "ucuz|ucuza|uygun fiyat*|en ucuz|papara|havale|iban|lira|anında teslim*"),
    ("Trade", "gold satılır|gold satıyorum|gold satılık|skin satıyorum|skin satılır|skin alınır|skin alıyorum|skin takas*|takas linki|takas teklifi|takas link*|key satıyorum"),
    ("Crypto", "bitcoin*|kripto*|ethereum|usdt|airdrop"),
    ("Profit", "para kazan*|yatırım*|garantili kazanç|günlük kazanç|ek gelir|ikiye katla*|paranızı katla*|paranı katla*|bahis|iddaa|kumarhane|evden çalış*|kaçak bahis"),
    ("Vote", "takımıma oy*|takımımıza oy*|bana oy ver*|oy verir misin*|oy verin|oy kullanır mısın*"),
    ("Staff", "steam yöneticisi*|steam admini*|ben steam admin*|ben adminim|steam destek ekibi*|steam yetkilisi*|steam çalışanı*|valve çalışanı*|resmi steam destek*|ben moderatörüm|yetkiliyim"),
    ("Support", "steam destek|destek ekibi"),
    ("Threat", "hesabınız ban*|hesabın ban*|hesabınız kapat*|hesabın kapat*|hesabınız askıya*|hesabınız engel*|ban yememek*|banlanacak*"),
    ("Mistake", "yanlışlıkla şikayet*|yanlışlıkla seni*|yanlışlıkla sizi*|yanlışlıkla report*|yanlışlıkla rapor*"),
    ("Login", "şifreni*|şifrenizi|doğrulama kodu*|hesabınızı doğrula*|hesabını doğrula*|steam ile giriş*|giriş yapın|steam guard|qr kod*|kodu bana gönder*"),
    ("Boost", "boost hizmet*|hesap boost*|boost yapılır|elo boost*|level kasılır|seviye kasılır|hesap kasılır|parayla boost|seviye yükseltme hizmet*"),

    # Spanish
    ("Free", "gratis|gratuito|gratuita|gratuitos|gratuitas"),
    ("Goods", "skins|aspectos|claves|clave de steam|codigos de steam|codigo de steam|saldo steam|saldo de steam|pavos|cartera de steam"),
    ("FreeGoods", "skins gratis|aspectos gratis|claves gratis|juegos gratis de steam|steam gratis|nitro gratis|regalo gratis|regalos gratis|dinero gratis|pavos gratis|saldo gratis|codigos gratis"),
    ("Give", "sorteo*|has ganado|has sido seleccionad*|felicidades ganaste|ganaste un*|tu premio|reclama tu premio|regalo skins"),
    ("Hurry", "haz clic*|haz click*|dale click*|dale clic|pincha aqui|mira mi perfil|enlace en mi perfil|link en mi perfil|en mi perfil|en mi bio|date prisa|apurate|solo hoy|primeros 10|primeros 50|primeros 100|primeras 50|primeras 100|reclama*|aprovecha*"),
    ("Contact", "agregame|añademe|agreguenme|añademe|mandame md|mandame mensaje|mandame un mensaje|escribeme|escribanme|hablame al|hablame por|md para|contactame|contacta con*|mensaje privado|por privado|al privado"),
    ("Away", "whatsapp|telegram|wasap|guasap|mi discord|unete a mi discord|por wsp|al wsp"),
    ("Card", "tarjeta* regalo|tarjeta* de regalo|tarjeta* de steam|tarjeta* steam|gift card*|giftcard*"),
    ("Account", "vendo cuenta*|vendo mi cuenta*|compro cuenta*|cuentas en venta|cuenta en venta|venta de cuentas|cambio cuenta*|cambio mi cuenta|cuentas baratas"),
    ("Money", "barato|baratos|baratas|barata|precio bajo|precios bajos|mejor precio|mejores precios|dolares|paypal|transferencia|bizum|mercado pago|entrega inmediata|dinero real"),
    ("Trade", "vendo oro por|vendo oro barato|compro oro por|vendo skins|compro skins|cambio skins|vendo claves|enlace de intercambio|link de intercambio|oferta de intercambio|trade link|venta de oro"),
    ("Crypto", "bitcoin*|criptomoneda*|cripto|criptos|ethereum|usdt|airdrop"),
    ("Profit", "gana dinero|ganar dinero|ganas dinero|invierte|inversion|inversiones|duplica tu*|duplicar tu*|duplicamos*|ingresos pasivos|ingresos extra|dinero facil|dinero rapido|ganancias diarias|ganancia garantizada|casino online|casino en linea|apuestas deportivas|trabaja desde casa|trabajo desde casa"),
    ("Vote", "vota por mi*|vota a mi equipo|votar por mi equipo|votar a mi equipo|voten por mi*|voten por nuestro*|vota por nuestro*|necesito tu voto|votad por mi|votad por nuestro*"),
    ("Staff", "soy administrador*|soy admin*|soy de steam|administrador de steam|admin de steam|soporte de steam te*|somos el soporte|somos soporte|equipo de steam|soy moderador*|empleado de steam|empleado de valve|moderador de steam|soporte oficial"),
    ("Support", "soporte de steam|soporte tecnico|soporte steam"),
    ("Threat", "tu cuenta sera*|tu cuenta va a ser|su cuenta sera*|tu cuenta ha sido*|su cuenta ha sido*|tu cuenta fue report*|reporte tu cuenta|cuenta suspendida|evitar el ban*|evitar el baneo|evitar la suspension|cuenta bloqueada"),
    ("Mistake", "te reporte por error|te he reportado|te denuncie por error"),
    ("Login", "tu contraseña|su contraseña|codigo de verificacion|verifica tu*|verificar tu*|verifique su*|inicia sesion*|iniciar sesion con steam|steam guard|codigo qr|confirma tu cuenta|enviame el codigo|mandame el codigo"),
    ("Boost", "servicio de boost*|servicio boost*|boost de cuenta*|subo tu cuenta|subimos tu cuenta|boosteo*|servicio de leveo|leveo cuentas|subo de nivel tu*|subimos nivel"),

    # French
    ("Free", "gratuit|gratuits|gratuite|gratuites|gratuitement|gratos|gratis"),
    ("Goods", "skins|cles steam|cle steam|cles de jeu|cle de jeu|code steam|codes steam|portefeuille steam"),
    ("FreeGoods", "skins gratuit*|skin gratuit|skins gratos|cles gratuit*|cles steam gratuit*|cle steam gratuite|nitro gratuit|jeux steam gratuits|cadeau gratuit|cadeaux gratuits|argent gratuit|codes gratuits"),
    ("Give", "tu as gagne un*|vous avez gagne*|tirage au sort|vous avez ete selectionne*|votre prix|felicitations vous|grand concours|giveaway"),
    ("Hurry", "clique ici|cliquez ici|clique sur*|cliquez sur*|regarde mon profil|lien sur mon profil|lien dans mon profil|lien dans ma bio|sur mon profil|voir mon profil|depeche*|depechez*|premiers 10|10 premiers|50 premiers|100 premiers|aujourd hui seulement|offre limitee|profitez*|reclame*"),
    ("Contact", "ajoute moi|ajoutez moi|mp moi|dm moi|viens mp|venez mp|en mp|contacte moi|contactez moi|ecris moi|ecrivez moi|message prive|contacter"),
    ("Away", "whatsapp|telegram|snapchat|mon discord|rejoins mon discord|rejoignez mon discord|mon snap"),
    ("Card", "carte* cadeau*|carte* steam|carte* prepayee*|gift card*|carte* google play|paysafecard"),
    ("Account", "vends compte*|vend compte*|vends mon compte|je vends mon compte|je vend mon compte|achete compte*|achat de compte*|vente de compte*|compte a vendre|comptes a vendre|echange compte*|comptes pas cher*"),
    ("Money", "pas cher|pas chers|moins cher*|meilleur prix|meilleurs prix|bas prix|paypal|virement|argent reel|livraison immediate|livraison rapide"),
    ("Trade", "vends or contre|vends de l or|vente d or|vends skins|vend skins|achete skins|vends des skins|echange skins|vends des cles|lien d echange|offre d echange|trade link"),
    ("Crypto", "bitcoin*|crypto|cryptomonnaie*|cryptos|ethereum|usdt|airdrop"),
    ("Profit", "gagner de l argent|gagne de l argent|gagnez de l argent|investir|investissement*|investissez|doublez votre*|double ton*|doublez vos|revenu passif|revenus passifs|argent facile|profit garanti|gains garantis|casino en ligne|paris sportifs|travail a domicile|par jour sans"),
    ("Vote", "vote pour mon equipe|votez pour mon equipe|vote pour notre equipe|votez pour notre*|vote pour moi|votez pour moi|besoin de ton vote|voter pour mon equipe"),
    ("Staff", "je suis admin*|je suis un admin*|admin steam|administrateur steam|administrateur de steam|je suis de steam|ici le support steam|support steam officiel|employe de steam|employe steam|employe de valve|moderateur steam|je suis moderateur*|equipe steam"),
    ("Support", "support steam|service client|support technique"),
    ("Threat", "ton compte va etre*|votre compte va etre*|votre compte sera*|ton compte sera*|votre compte a ete*|ton compte a ete*|signale ton compte|signale votre compte|eviter le ban*|eviter un ban*|compte suspendu|compte banni|compte sera banni"),
    ("Mistake", "signale par erreur|t ai signale|vous ai signale"),
    ("Login", "ton mot de passe|votre mot de passe|code de verification|verifie ton*|verifiez votre*|connecte toi avec steam|connectez vous*|connecte toi*|steam guard|qr code|code qr|confirme ton compte|confirmez votre*|envoie moi le code"),
    ("Boost", "service de boost*|boost de compte*|boosting|je monte ton compte|boost pas cher|service de leveling|power leveling|je boost*"),

    # German
    ("Free", "kostenlos|kostenlose|kostenloser|kostenloses|kostenlosen|gratis|umsonst"),
    ("Goods", "skins|steam key*|spiele key*|steam guthaben|steam code*|keys"),
    ("FreeGoods", "kostenlose skins|gratis skins|skins kostenlos|skins gratis|skins umsonst|gratis keys|kostenlose keys|gratis steam*|kostenlose steam*|gratis nitro|kostenloses nitro|gratis geschenk*|kostenloses geld|gratis geld"),
    ("Give", "gewinnspiel*|verlosung*|du hast gewonnen|sie haben gewonnen|herzlichen glückwunsch sie|dein gewinn|ihr gewinn|deinen gewinn|ihren gewinn|ausgewahlt worden|verlose"),
    ("Hurry", "klick hier|klicke hier|hier klicken|klickt hier|klick auf*|klicke auf den link|schau auf mein profil|link in meinem profil|link im profil|auf meinem profil|in meinem profil|beeil*|nur heute|ersten 10|ersten 50|ersten 100|jetzt sichern|sichere dir|sichert euch|letzte chance|solange der vorrat*"),
    ("Contact", "adde mich|added mich|add mich|füge mich hinzu|schreib mir|schreibt mir|schreib mich an|schreibt mich an|pn an mich|dm an mich|melde dich bei mir|meldet euch bei mir|kontaktiere*|kontaktiert mich|per pn|per dm"),
    ("Away", "whatsapp|telegram|mein discord|meinen discord|meinem discord|mein telegram"),
    ("Card", "geschenkkarte*|gutscheinkarte*|steam karte*|steamkarte*|guthabenkarte*|gift card*|paysafe*|geschenkgutschein*"),
    ("Account", "verkaufe account*|verkaufe acc|verkaufe meinen account|verkaufe mein konto|verkaufe steam account*|account zu verkaufen|accounts zu verkaufen|kaufe account*|kaufe deinen account|tausche account*|billige accounts|account verkauf|accounts billig"),
    ("Money", "billig|billige|billiger|günstig|günstige|bester preis|beste preise|paypal|überweisung|echtgeld|sofortlieferung|sofortige lieferung"),
    ("Trade", "verkaufe gold für*|gold zu verkaufen|verkaufe skins|kaufe skins|tausche skins|verkaufe keys|handelslink|tauschangebot|trade link|gold verkauf|verkaufe billig gold|billiges gold"),
    ("Crypto", "bitcoin*|krypto*|ethereum|usdt|airdrop*"),
    ("Profit", "geld verdienen|verdiene geld|geld verdient|schnelles geld|investiere*|investition*|investieren|passives einkommen|verdopple*|verdoppeln|garantierter gewinn|garantierte gewinne|taglich verdienen|online casino|sportwetten|von zu hause arbeiten|heimarbeit|pro tag verdienen"),
    ("Vote", "stimme für mein team|stimmt für mein team|stimmt für unser*|stimm für mein*|stimm für unser*|stimmt für mich|stimm für mich|vote für mein*|votet für mein*|votet für unser*|brauche deine stimme|abstimmen für mein*|für mein team abstimmen|für mein team stimmen"),
    ("Staff", "ich bin steam admin*|ich bin admin*|ich bin ein admin*|steam admin*|steam administrator|ich bin von steam|hier ist der steam support|hier ist der support|steam mitarbeiter*|valve mitarbeiter*|offizieller steam support|offizieller support|ich bin moderator*|steam moderator"),
    ("Support", "steam support|kundendienst|kundensupport"),
    ("Threat", "dein account wird*|dein konto wird*|ihr konto wird*|ihr account wird*|dein account wurde*|ihr konto wurde*|dein konto wurde*|deinen account gemeldet|sperre zu vermeiden|bann zu vermeiden|ban zu vermeiden|sperrung zu vermeiden"),
    ("Mistake", "aus versehen gemeldet|versehentlich gemeldet|habe dich gemeldet"),
    ("Login", "dein passwort|ihr passwort|deinem passwort|bestätigungscode|verifizier*|bestätige dein*|bestätigen sie*|melde dich mit steam*|mit steam anmelden|mit steam einloggen|steam guard|qr code|schick mir den code|logge dich*"),
    ("Boost", "boosting service*|boost service*|account boost*|booste dein*|level service*|levelservice|ich level dein*|bezahlter boost|boosting günstig"),

    # Italian
    ("Free", "gratis|gratuito|gratuita|gratuiti|gratuite|gratuitamente"),
    ("Goods", "skin|skins|chiavi steam|chiave steam|chiavi di gioco|codici steam|codice steam|saldo steam|portafoglio steam"),
    ("FreeGoods", "skin gratis|skin gratuit*|skins gratis|chiavi gratis|chiavi steam gratis|steam gratis|nitro gratis|regalo gratis|regali gratis|soldi gratis|codici gratis"),
    ("Give", "hai vinto|avete vinto|ha vinto un*|estrazione a premi|sei stato selezionat*|il tuo premio|ritira il premio|congratulazioni hai*|regalo skin|giveaway"),
    ("Hurry", "clicca qui|cliccate qui|clicca sul*|guarda il mio profilo|link nel mio profilo|link nel profilo|link in bio|nel mio profilo|sul mio profilo|sbrigati*|affrettat*|solo oggi|primi 10|primi 50|primi 100|ultima occasione|approfitta*|offerta limitata"),
    ("Contact", "aggiungimi|aggiungetemi|scrivimi|scrivetemi|contattami|contattatemi|contatta*|in privato|messaggio privato|mandami un messaggio|in dm"),
    ("Away", "whatsapp|telegram|mio discord|sul mio discord|mio telegram"),
    ("Card", "carta regalo|carte regalo|carta steam|carte steam|buono regalo|buoni regalo|gift card*|carte prepagate|paysafecard"),
    ("Account", "vendo account*|vendo il mio account|compro account*|account in vendita|vendita account|scambio account*|account economici|acquisto account*"),
    ("Money", "economico|economici|prezzi bassi|prezzo basso|miglior prezzo|migliori prezzi|a poco prezzo|paypal|bonifico|postepay|soldi veri|consegna immediata|poco prezzo"),
    ("Trade", "vendo oro per|vendo skin*|compro skin*|scambio skin*|vendo chiavi|link di scambio|offerta di scambio|trade link|vendita oro"),
    ("Crypto", "bitcoin*|criptovalut*|cripto|crypto|ethereum|usdt|airdrop"),
    ("Profit", "guadagna soldi|guadagnare soldi|guadagna fino*|guadagna*|investi|investimento|investimenti|investire|raddoppia*|reddito passivo|soldi facili|guadagno garantito|casino online|scommesse sportive|lavoro da casa|lavora da casa"),
    ("Vote", "vota per il mio*|vota la mia squadra|votate la mia squadra|votate per il mio*|votate per la mia|votate per noi|votate per me|vota il mio team|votate il mio team|vota per noi|vota per me|ho bisogno del tuo voto"),
    ("Staff", "sono un admin*|sono admin*|sono amministratore*|admin di steam|amministratore di steam|amministratore steam|sono di steam|supporto ufficiale|supporto steam ufficiale|siamo il supporto|dipendente di steam|dipendente steam|dipendente di valve|moderatore di steam|moderatore steam|sono un moderatore"),
    ("Support", "supporto steam|assistenza steam|assistenza clienti"),
    ("Threat", "il tuo account sara*|il tuo account verra*|il suo account sara*|il tuo account e stato*|evitare il ban*|evitare la sospensione|account sospeso|account bloccato"),
    ("Mistake", "segnalato per errore|ho segnalato il tuo*|ti ho segnalato"),
    ("Login", "la tua password|codice di verifica|verifica il tuo*|verificare il tuo*|accedi con steam|accedi tramite steam|accedi a steam|effettua il login|steam guard|codice qr|qr code|conferma il tuo*|mandami il codice"),
    ("Boost", "servizio di boost*|servizio boost*|boost account*|servizio di leveling|boosting|livello il tuo account|boost economico"),

    # Polish
    ("Free", "darmowe|darmowy|darmowa|darmowych|za darmo|gratis|za free"),
    ("Goods", "skiny|skinów|skinow|klucze steam|klucz steam|klucze do gier|kod steam|kody steam|portfel steam"),
    ("FreeGoods", "darmowe skiny|darmowe skinki|skiny za darmo|darmowe klucze|darmowy klucz steam|klucze za darmo|darmowe steam*|darmowe nitro|darmowy prezent|darmowe prezenty|darmowa kasa|darmowe kody"),
    ("Give", "rozdaje|rozdajemy|rozdawajka*|wygrałeś*|wygrałaś*|losowanie nagród|konkurs z nagrodami|twoja nagroda|zostałeś wybrany|gratulacje wygra*"),
    ("Hurry", "kliknij tutaj|kliknij tu|kliknij w link|kliknij link|wejdź w link|zobacz mój profil|link w profilu|link na profilu|link w moim profilu|na moim profilu|w moim profilu|pospiesz*|śpiesz*|tylko dziś|tylko dzisiaj|pierwsze 10|pierwsze 50|pierwszych 10|pierwszych 50|pierwszych 100|ostatnia szansa|odbierz*"),
    ("Contact", "dodaj mnie|dodajcie mnie|napisz do mnie|piszcie do mnie|pisz priv*|napisz na priv*|na priv|pw do mnie|skontaktuj się*|piszcie na priv*|wiadomość prywatn*"),
    ("Away", "whatsapp*|telegram*|mój discord|na mój discord|messenger"),
    ("Card", "karta podarunkowa|karty podarunkowe|karte podarunkowa|kart podarunkowych|karta steam|karty steam|doładowanie steam|doładowania steam|gift card*|paysafecard"),
    ("Account", "sprzedam konto|sprzedam konta|sprzedaje konto|sprzedaje konta|sprzedam swoje konto|kupie konto|kupie konta|konto na sprzedaż|konta na sprzedaż|wymienie konto|tanie konta"),
    ("Money", "tanio|tanie|najtaniej|niska cena|niskie ceny|najlepsze ceny|najlepsza cena|przelew*|blik|paypal|prawdziwe pieniądze|szybka dostawa|natychmiastowa dostawa"),
    ("Trade", "sprzedam gold|sprzedam złoto za|sprzedam skiny|sprzedaje skiny|kupie skiny|wymienie skiny|sprzedam klucze|link do wymiany|oferta wymiany|trade link|link do trade*"),
    ("Crypto", "bitcoin*|krypto*|kryptowalut*|ethereum|usdt|airdrop"),
    ("Profit", "zarabiaj*|zarobisz|zarób*|łatwa kasa|łatwe pieniądze|szybka kasa|inwestycj*|inwestuj*|zainwestuj*|podwój*|podwoimy|pasywny dochód|dochód pasywny|gwarantowany zysk|gwarantowane zyski|kasyno|zakłady bukmacherskie|praca w domu|praca z domu"),
    ("Vote", "zagłosuj na moj*|zagłosuj na nasz*|głosuj na moj*|głosuj na nasz*|głosujcie na moj*|głosujcie na nasz*|zagłosujcie na moj*|zagłosujcie na nasz*|oddaj głos na moj*|oddaj głos na nasz*|potrzebuje twojego głosu"),
    ("Staff", "jestem adminem*|jestem administratorem*|admin steam|administrator steam|jestem ze steam*|jestem z pomocy steam|tu pomoc techniczna|tu support steam|oficjalna pomoc steam|pracownik steam|pracownikiem steam|pracownik valve|moderator steam|jestem moderatorem*"),
    ("Support", "pomoc steam|pomoc techniczna|support steam"),
    ("Threat", "twoje konto zostanie*|twoje konto będzie*|twoje konto zostało*|pana konto*|uniknąć bana|uniknąć blokady|konto zawieszone|konto zablokowane"),
    ("Mistake", "zgłosiłem cię*|zgłosiłem twoje*|przez pomyłkę zgłosiłem*|przypadkowo zgłosiłem*"),
    ("Login", "twoje hasło|swoje hasło|podaj hasło|kod weryfikacyjny|kodu weryfikacyjnego|zweryfikuj*|zaloguj się*|steam guard|kod qr|potwierdź swoje konto|potwierdź konto|wyślij mi kod|login i hasło"),
    ("Boost", "usługi boost*|usługa boost*|boost konta|boost kont|boosting|podbije konto|wbije level*|wbijam levele|expienie kont|levelowanie kont|tani boost"),

    # Portuguese (Brazil)
    ("Free", "grátis|gratuito|gratuita|gratuitos|gratuitas|de graça"),
    ("Goods", "skins|chaves steam|chave steam|keys|código steam|códigos steam|saldo steam|carteira steam|saldo na steam"),
    ("FreeGoods", "skins grátis|skin grátis|skins de graça|chaves grátis|keys grátis|steam grátis|nitro grátis|presente grátis|presentes grátis|dinheiro grátis|robux grátis|códigos grátis"),
    ("Give", "sorteio*|você ganhou|vocês ganharam|você foi selecionad*|seu prêmio|resgate seu prêmio|parabéns você*|dando skins"),
    ("Hurry", "clique aqui|clica aqui|clique no link|clica no link|veja meu perfil|olha meu perfil|link no meu perfil|link no perfil|link na bio|no meu perfil|na minha bio|corre*|só hoje|somente hoje|primeiros 10|primeiros 50|primeiros 100|primeiras 50|últimas vagas|última chance|resgate*|aproveite*"),
    ("Contact", "me adiciona|me adicione|me adicionem|me add|chama no pv|chama no privado|chama na dm|me chama|me chamem|chama inbox|manda mensagem|mande mensagem|entre em contato|no pv|no privado"),
    ("Away", "whatsapp|telegram|whats|zap|zapzap|meu discord|no zap|no whats"),
    ("Card", "cartão presente|cartões presente|vale presente|cartão steam|gift card*|giftcard*|cartão pré pago"),
    ("Account", "vendo conta*|vendo minha conta|compro conta*|contas à venda|conta à venda|venda de contas|troco conta*|troco minha conta|contas baratas|alugo conta*"),
    ("Money", "barato|barata|baratos|baratas|preço baixo|preços baixos|melhor preço|melhores preços|pix|reais|dinheiro real|entrega imediata|entrega rápida|boleto"),
    ("Trade", "vendo gold|vendo ouro por|compro gold|vendo skins|compro skins|troco skins|vendo chaves|vendo keys|link de troca|proposta de troca|oferta de troca|trade link|venda de gold"),
    ("Crypto", "bitcoin*|criptomoeda*|cripto|criptos|ethereum|usdt|airdrop"),
    ("Profit", "ganhe dinheiro|ganhar dinheiro|ganhe até|invista|investimento|investimentos|investir|dobre seu*|dobrar seu*|dobramos seu*|renda extra|renda passiva|dinheiro fácil|dinheiro rápido|lucro garantido|lucro diário|cassino online|cassino|apostas esportivas|trabalhe em casa|jogo do tigrinho|tigrinho"),
    ("Vote", "vote no meu time|votem no meu time|vota no meu time|vote na minha*|votem na minha*|vota na minha*|vote em mim|votem em mim|vote no nosso*|votem no nosso*|preciso do seu voto|votar no meu time"),
    ("Staff", "sou admin*|sou administrador*|admin da steam|administrador da steam|sou da steam|sou o suporte|suporte oficial|aqui é o suporte*|somos do suporte*|funcionário da steam|funcionário da valve|moderador da steam|sou moderador*|equipe da steam"),
    ("Support", "suporte steam|suporte da steam|suporte técnico"),
    ("Threat", "sua conta será*|sua conta vai ser*|sua conta foi*|evitar o ban*|evitar o banimento|conta suspensa|conta bloqueada|evitar a suspensão"),
    ("Mistake", "denunciei você*|te denunciei*|reportei você*|te reportei*|denunciei sua conta*|reportei sua conta*"),
    ("Login", "sua senha|código de verificação|verifique sua*|verificar sua*|faça login*|entre com a steam|entrar com a steam|login pela steam|steam guard|código qr|qr code|confirme sua conta|me manda o código|me envie o código|me passa o código"),
    ("Boost", "serviço de boost*|boost de conta*|elojob|elo job|upo sua conta|upamos sua conta|faço boost|boost barato|job de nível|upo conta*"),

    # Chinese, traditional and simplified
    ("Free", "免費|免费|白嫖|免錢"),
    ("Goods", "皮膚|皮肤|飾品|饰品|遊戲序號|激活码|啟動碼|兑换码|兌換碼|錢包碼|钱包码|steam鑰匙"),
    ("FreeGoods", "免費皮膚|免费皮肤|免費送皮膚|免费送皮肤|皮膚免費|皮肤免费|免費領皮膚|免费领皮肤|免費領取|免费领取|免費steam|免费steam|免費序號|免费激活码|免費鑰匙|免費禮物|免费礼物|免费送"),
    ("Give", "恭喜你中獎|恭喜你中奖|恭喜您中獎|恭喜您中奖|中獎|中奖|抽獎活動|抽奖活动|大放送|福利群|獎品|奖品"),
    ("Hurry", "點擊這裡|点击这里|點此|点此|點擊連結|点击链接|點擊鏈接|看我主頁|看我主页|看我的個人檔案|看我的资料|看我资料|限時|限时|前100名|前50名|前10名|僅限今天|仅限今天|手慢无|手慢無|先到先得|速來|速来"),
    ("Contact", "加我好友|加好友領|加好友领|私訊我|私信我|私聊我|密我|聯繫我|联系我|聯絡我|联络我|請加|请加我|加我|滴滴我"),
    ("Away", "加微信|加薇信|加威信|加v信|微信號|微信号|微信群|加qq|qq群|加群|加line|加賴|加赖|電報群|电报群|telegram|whatsapp|扣扣群|加扣扣|vx"),
    ("Card", "禮品卡|礼品卡|點數卡|点卡|steam卡|充值卡|禮物卡|礼物卡|儲值卡|储值卡"),
    ("Account", "賣帳號|卖账号|賣賬號|卖帐号|出售帳號|出售账号|收購帳號|收购账号|收帳號|收账号|帳號出售|账号出售|出号|賣號|卖号|帳號交易|账号交易|帳號買賣|账号买卖"),
    ("Money", "便宜|低價|低价|最低價|最低价|特價|特价|支付寶|支付宝|現金|现金|人民幣|人民币|轉帳|转账|秒發貨|秒发货|代付"),
    ("Trade", "出售金幣|出售金币|賣金幣|卖金币|金幣出售|金币出售|收購皮膚|收购皮肤|出售皮膚|出售皮肤|賣皮膚|卖皮肤|交易鏈接|交易链接|交易連結|交易報價|交易报价|代充|低价充值|低價儲值"),
    ("Crypto", "比特幣|比特币|虛擬貨幣|虚拟货币|加密貨幣|加密货币|以太坊|空投|泰達幣|泰达币|usdt"),
    ("Profit", "賺錢|赚钱|日賺|日赚|月入|投資|投资|穩賺|稳赚|翻倍|高回報|高回报|被動收入|被动收入|兼職|兼职|刷單|刷单|博彩|線上賭場|在线赌场|真人荷官|百家樂|百家乐"),
    ("Vote", "給我的隊伍投票|给我的队伍投票|投我一票|投票給我|投票给我|幫我投票|帮我投票|幫忙投票|帮忙投票|投我們|投我们|為我們投票|为我们投票"),
    ("Staff", "我是steam管理員|我是steam管理员|steam管理員|steam管理员|我是管理員|我是管理员|官方客服|steam官方|我是客服|steam員工|steam员工|valve員工|valve员工|我是gm|官方人員|官方人员"),
    ("Support", "steam客服|客服中心|聯繫客服|联系客服"),
    ("Threat", "你的帳號將|你的账号将|您的帳號將|您的账号将|你的帳號會被|你的账号会被|帳號已被舉報|账号已被举报|帳號將被封|账号将被封|避免被封|避免封號|避免封号|帳號異常|账号异常|即將被封|即将被封"),
    ("Mistake", "誤舉報|误举报|不小心舉報|不小心举报"),
    ("Login", "你的密碼|你的密码|您的密碼|您的密码|驗證碼|验证码|登錄驗證|登录验证|登入驗證|驗證你的帳號|验证你的账号|驗證您的|验证您的|掃描二維碼|扫描二维码|掃碼|扫码|二維碼|steam令牌|手機令牌|手机令牌|帳號密碼|账号密码|登入steam|登录steam"),
    ("Boost", "代練|代练|代打|陪玩|代肝|代刷|帶練|带练|代升級|代升级|上分服務|上分服务"),

    # Arabic
    ("Free", "مجانا|مجاني|مجانية|المجاني|المجانية|ببلاش"),
    ("Goods", "سكنات|سكن|السكنات|سكينات|مفاتيح ستيم|مفتاح ستيم|كود ستيم|اكواد ستيم|رصيد ستيم|اكواد"),
    ("FreeGoods", "سكنات مجانا|سكنات مجانية|سكن مجاني|مفاتيح مجانية|اكواد مجانية|كود مجاني|العاب مجانية على ستيم|هدايا مجانية|هدية مجانية|رصيد مجاني|نيترو مجانا|نيترو مجاني"),
    ("Give", "ربحت|لقد ربحت|لقد فزت|مبروك ربحت|مسابقة وجوائز|جائزتك|سحب على|تم اختيارك"),
    ("Hurry", "اضغط هنا|اضغط على الرابط|اضغط الرابط|ادخل الرابط|الرابط في*|رابط في البايو|شوف بروفايلي|في بروفايلي|في ملفي الشخصي|اسرع|بسرعة قبل|لفترة محدودة|اليوم فقط|اول 10|اول 50|اول 100|استلم|احصل على"),
    ("Contact", "ضيفني|اضفني|ضيفوني|اضيفوني|راسلني|راسلوني|كلمني خاص|كلموني خاص|خاص|تواصل معي|تواصلوا معي|للتواصل|ارسل لي"),
    ("Away", "واتساب|الواتساب|واتس|تلجرام|تليجرام|تيليجرام|تلغرام|التلجرام|سناب|سيرفري"),
    ("Card", "بطاقة هدايا|بطاقات هدايا|بطاقة ستيم|بطاقات ستيم|بطاقة جوجل*|بطاقات شحن|بطاقة ايتونز|بطاقات ايتونز|بطاقة هدية"),
    ("Account", "بيع حساب*|ابيع حساب*|ابيع حسابي|للبيع حساب*|حساب للبيع|حسابات للبيع|شراء حساب*|اشتري حساب*|ابدل حساب*|حسابات رخيصة"),
    ("Money", "رخيص|رخيصة|ارخص|باسعار*|سعر مناسب|دولار|ريال|باي بال|بايبال|تحويل بنكي|تسليم فوري|فلوس حقيقية"),
    ("Trade", "ابيع ذهب|بيع ذهب|ذهب للبيع|ابيع سكنات|بيع سكنات|اشتري سكنات|تبديل سكنات|رابط التبادل|رابط التريد|عرض تبادل|ابيع مفاتيح"),
    ("Crypto", "بتكوين|بيتكوين|البيتكوين|عملات رقمية|العملات الرقمية|عملة رقمية|كريبتو|ايثيريوم|ايردروب"),
    ("Profit", "اربح المال|اربح فلوس|ربح المال|كسب المال|استثمر*|استثمار*|ضاعف*|ربح مضمون|ارباح يومية|ارباح مضمونة|دخل اضافي|دخل سلبي|دخل يومي|كازينو|مراهنات|العمل من المنزل|رهان"),
    ("Vote", "صوت لفريقي|صوتوا لفريقي|صوت لفريقنا|صوتوا لفريقنا|صوت لي|صوتوا لي|احتاج صوتك|التصويت لفريقي"),
    ("Staff", "انا مشرف*|انا ادمن*|مشرف ستيم|ادمن ستيم|مسؤول ستيم|انا من ستيم|معك دعم ستيم|دعم ستيم الرسمي|الدعم الرسمي|موظف ستيم|موظف في ستيم|موظف فالف|ادارة ستيم"),
    ("Support", "دعم ستيم|الدعم الفني|خدمة العملاء"),
    ("Threat", "سيتم حظر*|سيتم اغلاق*|سوف يتم حظر*|حسابك سيتم*|حسابك سوف*|تم حظر حسابك|تم تعليق حسابك|لتجنب الحظر|لتفادي الحظر|سيحظر حسابك"),
    ("Mistake", "بلغت عنك*|بلغت عليك*|بلغت على حسابك|ابلغت عنك*"),
    ("Login", "كلمة السر الخاصة*|كلمة المرور الخاصة*|كلمة مرورك|كلمة سرك|رمز التحقق|كود التحقق|سجل الدخول*|سجل دخولك|تحقق من حسابك|اكد حسابك|تاكيد حسابك|رمز qr|ستيم جارد|ارسل لي الكود"),
    ("Boost", "خدمة رفع*|رفع لفل*|رفع مستوى الحساب|تلفيل حساب*|رفع حسابات|خدمات رفع*|بوست حساب*"),
)

# Right behind a number, a price (Price): "200 silver" is none.
CURRENCY = "usd|eur|gbp|euro|euros|dollar|dollars|bucks|rub|руб|рублей|р|tl|lira|pln|zl|zlotych|brl|reais|krw|jpy|cny|rmb|twd|mxn|pesos|sar|dolares|dolar|dolarów|دولار|ريال"
CURRENCY_SIGNS = "$€£¥₩₺₽₹＄￡￥￦"
CURRENCY_CJK = "원|円|元|块|塊|ドル|美元|美金|만원|달러|유로|ユーロ"

# A name that claims an office (with any message).
OFFICE = ("steam support|steam admin*|steam moderator*|steam official|official steam|valve support|valve admin*|valve employee*|administrator|game master|server admin*|pearl abyss support|pearl abyss admin*|"
    "поддержка steam|поддержка стим|администратор*|steam destek|soporte steam|soporte de steam|support steam|supporto steam|pomoc steam|suporte steam|دعم ستيم|스팀고객지원|스팀관리자|steamサポート|steam管理者|steam客服|steam管理員|steam管理员|官方客服")

# ---- repeats --------------------------------------------------------------

# What many say at the same moment, or one says again and again: no wave, no repeat.
COMMON = (
    "hi|hello|hey|hi all|hi everyone|hello everyone|hey everyone|hi guys|hello guys|hey guys|good morning|good morning everyone|good evening|good evening everyone|good night|good night everyone|good luck|good luck everyone|have a nice day|have a good day|happy new year|happy new year everyone|happy new year guys|happy new year to everyone|happy new year to all|merry christmas|merry christmas everyone|happy holidays|happy easter|happy halloween|welcome|welcome to the chat|welcome back|welcome everyone|thanks|thank you|thank you very much|thank you so much|thanks a lot|thanks everyone|thanks guys|you are welcome|youre welcome|no problem|congratulations|congrats|see you|see you later|see you tomorrow|bye|bye everyone|lol|lmao|rofl|haha|gg|gg wp|ggwp|wp|nice|ok|okay|yes|no|yeah|yep|nope|same|same here|what|why|brb|afk|ty|thx|np|wow|cool|true|i agree|i dont know|no idea|me too|does anyone know|is anyone here|anyone here|hello from germany|hello from brazil|first time here|first time here hello|hello first time here|is this thing working|does this chat work|can anyone hear me|where is everyone from|where are you all from",
    "안녕|안녕하세요|안녕하세요여러분|안녕하세요 여러분|반갑습니다|반가워요|감사합니다|고맙습니다|새해 복 많이 받으세요|새해복많이받으세요|메리 크리스마스|수고하세요|수고하셨습니다|안녕히 주무세요|좋은 아침입니다|좋은 아침이에요|좋은 아침|좋은 밤 되세요|축하합니다|축하드립니다|ㅋㅋㅋ|ㅎㅎㅎ|ㅇㅇ|ㄴㄴ|네|아니요",
    "こんにちは|こんばんは|おはよう|おはようございます|皆さんこんにちは|皆さんおはようございます|おはようございます皆さん|皆さんこんばんは|みなさんこんにちは|ありがとう|ありがとうございます|ありがとうございました|よろしくお願いします|よろしく|おやすみ|おやすみなさい|お疲れ様です|お疲れ様でした|おつかれさまでした|あけましておめでとう|あけましておめでとうございます|明けましておめでとうございます|メリークリスマス|おめでとう|おめでとうございます|はい|いいえ|なるほど|www|草",
    "привет|всем привет|привет всем|здравствуйте|доброе утро|доброе утро всем|добрый день|добрый вечер|всем добрый вечер|спокойной ночи|всем спокойной ночи|доброй ночи|всем доброй ночи|спасибо|большое спасибо|спасибо большое|всем спасибо|пожалуйста|с новым годом|всех с новым годом|с новым годом всех|с рождеством|с праздником|поздравляю|удачи|всем удачи|пока|всем пока|да|нет|ок|лол|хаха|понятно",
    "merhaba|herkese merhaba|selam|selamlar|selam millet|günaydın|herkese günaydın|iyi akşamlar|herkese iyi akşamlar|iyi geceler|herkese iyi geceler|teşekkürler|teşekkür ederim|çok teşekkürler|çok teşekkür ederim|rica ederim|mutlu yıllar|herkese mutlu yıllar|iyi yıllar|iyi oyunlar|iyi oyunlar herkese|kolay gelsin|hoş geldin|hoş geldiniz|görüşürüz|evet|hayır|tamam|tebrikler",
    "hola|hola a todos|hola gente|buenos días|buenos días a todos|buenas tardes|buenas tardes a todos|buenas noches|buenas noches a todos|buenas|gracias|muchas gracias|muchísimas gracias|de nada|feliz año nuevo|feliz año nuevo a todos|feliz año|feliz año a todos|feliz navidad|feliz navidad a todos|buena suerte|hasta luego|hasta mañana|adios|bienvenido|bienvenidos|felicidades|si|no|vale|jaja|jajaja",
    "bonjour|bonjour à tous|bonjour tout le monde|salut|salut à tous|salut tout le monde|bonsoir|bonsoir à tous|bonsoir tout le monde|bonne nuit|bonne nuit à tous|bonne nuit tout le monde|bonne journée|bonne soirée|merci|merci beaucoup|merci à tous|merci bien|de rien|bonne année|bonne année à tous|bonne année à toutes et à tous|joyeux noël|joyeux noël à tous|bon jeu|bon jeu à tous|bonne chance|à plus|à demain|bienvenue|félicitations|oui|non|mdr|ptdr|daccord",
    "hallo|hallo zusammen|hallo leute|hi zusammen|moin|moin zusammen|moin moin|servus|guten morgen|guten morgen zusammen|guten tag|guten abend|guten abend zusammen|gute nacht|gute nacht zusammen|danke|danke schön|dankeschön|vielen dank|danke euch|bitte|gern geschehen|frohes neues|frohes neues jahr|frohes neues jahr euch allen|ein frohes neues jahr|frohes neues jahr zusammen|frohes neues zusammen|guten rutsch|frohe weihnachten|frohe weihnachten euch allen|viel spaß|viel spaß euch|viel glück|bis später|bis morgen|tschüss|willkommen|glückwunsch|herzlichen glückwunsch|ja|nein|genau|stimmt",
    "ciao|ciao a tutti|ciao ragazzi|buongiorno|buongiorno a tutti|buonasera|buonasera a tutti|buona notte|buonanotte|buonanotte a tutti|grazie|grazie mille|grazie a tutti|prego|buon anno|buon anno a tutti|felice anno nuovo|buon natale|buon natale a tutti|buona fortuna|buon divertimento|a dopo|a domani|benvenuto|benvenuti|complimenti|auguri|auguri a tutti|si|no|va bene",
    "cześć|cześć wszystkim|hej|hej wszystkim|siema|siemka|witam|witam wszystkich|witajcie|dzień dobry|dzień dobry wszystkim|dobry wieczór|dobranoc|dobranoc wszystkim|dzięki|dziękuję|dziękuję bardzo|dzięki wielkie|bardzo dziękuję|nie ma za co|szczęśliwego nowego roku|szczęśliwego nowego roku wszystkim|wesołych świąt|wesołych świąt wszystkim|powodzenia|do zobaczenia|do jutra|na razie|gratulacje|tak|nie|dobra|spoko",
    "oi|oi gente|oi pessoal|olá|olá a todos|olá pessoal|e aí galera|e aí pessoal|bom dia|bom dia a todos|bom dia pessoal|bom dia galera|boa tarde|boa tarde a todos|boa tarde pessoal|boa noite|boa noite a todos|boa noite pessoal|boa noite galera|obrigado|obrigada|muito obrigado|muito obrigada|valeu|valeu galera|de nada|feliz ano novo|feliz ano novo a todos|feliz ano novo pessoal|feliz ano novo galera|feliz natal|feliz natal a todos|boa sorte|até mais|até amanhã|tchau|bem vindo|bem vindos|parabéns|sim|não|kkk|kkkk|blz|tmj",
    "大家好|你好|您好|各位好|早安|早上好|大家早上好|大家早安|晚安|大家晚安|晚上好|大家晚上好|謝謝|谢谢|謝謝大家|谢谢大家|非常感謝|非常感谢|新年快樂|新年快乐|大家新年快樂|大家新年快乐|祝大家新年快樂|祝大家新年快乐|聖誕快樂|圣诞快乐|恭喜發財|恭喜发财|恭喜|再見|再见|哈哈|哈哈哈|好的|是的|不客氣|不客气|辛苦了|666",
    "السلام عليكم|السلام عليكم ورحمة الله|السلام عليكم ورحمة الله وبركاته|وعليكم السلام|وعليكم السلام ورحمة الله|وعليكم السلام ورحمة الله وبركاته|مرحبا|مرحبا بالجميع|اهلا|اهلا وسهلا|صباح الخير|صباح الخير جميعا|مساء الخير|مساء الخير جميعا|تصبحون على خير|شكرا|شكرا جزيلا|شكرا لكم|عفوا|كل عام وانتم بخير|سنة جديدة سعيدة|عيد مبارك|رمضان كريم|رمضان مبارك|مبروك|نعم|لا|ههههه|مع السلامة",
)

# What many ask at the same moment: no wave. Of one it is still a repeat.
ASKED = ("is the server down|is the server down again|is the server down for you too|are the servers down|are the servers down again|server down|servers down|did the game just crash|did your game just crash|did anyone elses game crash|anyone else lagging|is anyone else lagging|is there an update|is there a new update|new update is out|is steam down|"
    "ist der server down|sind die server down|server down bei euch|le serveur est mort|les serveurs sont down|le serveur est down|servidor caido|se cayo el servidor|se cayeron los servidores|estan caidos los servidores|il server è giù|i server sono giù|czy serwer padł|serwery padły|o servidor caiu|os servidores cairam|servidor caiu|"
    "sunucu çöktü mü|sunucular çöktü mü|сервер упал|сервера упали|сервер лежит|у всех упал сервер|서버 터졌나요|서버 다운인가요|서버 터짐|サーバー落ちた|サーバー落ちてる|鯖落ち|伺服器掛了嗎|伺服器掛了|服务器挂了吗|服务器挂了|السيرفر طافي|السيرفر واقع")
