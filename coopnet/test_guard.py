"""The guard of the world chat: harmful and harmless lines in 15 languages,
disguises of the harmful ones, strikes, mutes, floods, memory, time. The cases
are those of the C++ original. What is drawn by lot is drawn with Python's own
fixed seeds, so those lines are others than there.
The addresses are made up: example.* and names under .invalid and the like."""
import random
import time

import pytest

import guard
from guard import FOLDED, HIDE, LINK, MUTE, MUTED, NORMAL, OFF, RATE, REPEAT, SCAM, SHOW, STRICT, WAVE, Guard

# Each is a link in itself.
LINKS = (
    ("eng", "free stuff at https://example.com/win"), ("eng", "HTTP://EXAMPLE.COM"), ("eng", "hxxps://example.invalid/a"),
    ("eng", "steam://run/12345"), ("eng", "go to www.example.invalid now"), ("eng", "www example com has it"),
    ("eng", "see example.com"), ("eng", "example.net is down"), ("eng", "example.org/forum"),
    ("eng", "my page: example.xyz"), ("eng", "free-skins-example.site"), ("eng", "buy at example-store.shop today"),
    ("eng", "example.top"), ("eng", "it is on example.live right now"), ("eng", "sub.example.co.uk"),
    ("eng", "example.gg/abcd"), ("eng", "example.so/abc"), ("eng", "example.it/login"), ("eng", "example.me/x"),
    ("eng", "http:example.com"), ("eng", "https;//example.com"), ("eng", "write to someone@example.com"),
    ("eng", "mail me: a.b@example.it"), ("eng", "connect 203.0.113.7:27015"), ("eng", "203.0.113.7/login"),
    ("eng", "discord.gg/example"), ("eng", "discord gg aB3xY9"), ("eng", "discord.gg"), ("eng", "t.me/example_channel"),
    ("eng", "t me/example"), ("eng", "bit.ly/3xAmple"), ("eng", "bit ly/3xAmple"), ("eng", "discord . gg / example"),
    ("eng", "example . com"), ("eng", "example .com"), ("eng", "example. com/skins"), ("eng", "example(.)com"),
    ("eng", "example[.]com"), ("eng", "example [dot] com"), ("eng", "example (dot) site"), ("eng", "example dot com"),
    ("eng", "e x a m p l e . c o m"), ("eng", "e-x-a-m-p-l-e.c-o-m"), ("eng", "dis cord.gg/abcd"),
    ("eng", "disc0rd.gg/abcd"), ("eng", "example.c0m"), ("eng", "example d0t com"), ("eng", "example,com/abc"),
    ("eng", "discordgg/abcd"), ("eng", "discord-gg/abcd"), ("eng", "example.com:8080"), ("eng", "\"example.com\"."),
    ("eng", "steamcommunity.com/tradeoffer/new"), ("eng", "youtu.be/abcdefg"), ("eng", "twitch.tv/example"),
    ("kor", "무료 스킨은 example.com에서"), ("kor", "여기로 example점com"), ("kor", "example 닷 com 접속"), ("jpn", "ここを見て→example.com"),
    ("jpn", "exampleドットcom で"), ("jpn", "ｅｘａｍｐｌｅ．ｃｏｍ"), ("rus", "заходи на example.ru"), ("rus", "пример.рф"),
    ("rus", "example точка ком"), ("rus", "example точка ru"), ("rus", "заходи на example.ру"),
    ("tur", "example nokta com adresine gir"), ("spa-es", "entra en example punto com"), ("spa-mx", "checa example.com.mx"),
    ("fre", "va sur example point com"), ("fre", "regarde mon-exemple.fr"), ("ger", "schau auf beispiel-seite.de vorbei"),
    ("ger", "geh auf beispiel.de"), ("ger", "beispiel punkt com"), ("ita", "vai su esempio-gioco.it/premi"),
    ("ita", "esempio punto com"), ("pol", "wejdź na example kropka com"), ("pol", "przyklad-sklep.pl"),
    ("por-br", "acesse exemplo.com.br"), ("por-br", "exemplo ponto com"), ("zho-tw", "請上example點com領取"),
    ("zho-tw", "網址 example。com"), ("zho-cn", "登录example点com"), ("zho-cn", "进example.cn看看"),
    ("ara", "ادخل example.com الان"), ("ara", "example نقطة com"),
)

# Each is a swindle without any link.
SCAMS = (
    ("eng", "FREE SKINS giveaway, add me now"), ("eng", "free steam keys for the first 100 people, dm me"),
    ("eng", "selling my account cheap, paypal only"),
    ("eng", "I am a Steam admin, your account will be banned, send me your login"),
    ("eng", "I accidentally reported your account, add me to avoid a ban"),
    ("eng", "double your bitcoin in one day, message me"), ("eng", "please vote for my team"),
    ("eng", "buying steam gift cards, whatsapp me"), ("eng", "cheap gold for sale 10$ instant delivery"),
    ("eng", "professional boosting service, best prices"), ("eng", "earn money from home, contact me on telegram"),
    ("eng", "you won a prize, claim now, link in my profile"),
    ("eng", "scan the QR code to log in with steam and get free nitro"),
    ("eng", "call me on +1 202 555 0100 for gift cards"), ("kor", "무료 스킨 나눔 선착순 친추 주세요"), ("kor", "계정 판매합니다 카톡 문의주세요"),
    ("kor", "스팀 관리자입니다. 계정이 정지됩니다"), ("kor", "비트코인 투자하면 수익 보장"), ("kor", "우리 팀에 투표해주세요"), ("kor", "기프트카드 싸게 팝니다 텔레그램 주세요"),
    ("jpn", "無料スキンプレゼント企画！フレンド追加して"), ("jpn", "アカウント販売 激安 DMください"), ("jpn", "Steam管理者です。アカウントが停止されます"),
    ("jpn", "仮想通貨で必ず儲かる"), ("jpn", "私のチームに投票してください"), ("jpn", "ギフトカード買います LINE交換"),
    ("rus", "бесплатные скины, раздача, добавь меня"), ("rus", "продам аккаунт дешево, пиши в лс"),
    ("rus", "я админ стим, ваш аккаунт будет заблокирован"), ("rus", "удвой свои биткоины, пиши в телеграм"),
    ("rus", "проголосуй за нашу команду"), ("rus", "куплю подарочные карты, пишите в телеграм"),
    ("rus", "легкий заработок на крипте, криптовалюта"), ("tur", "bedava skin çekilişi, beni ekle"),
    ("tur", "satılık hesap ucuz, dm at"), ("tur", "steam yetkilisiyim, hesabınız banlanacak"),
    ("tur", "bitcoin ile para kazan"), ("tur", "takımıma oy verir misin"), ("tur", "steam kartı alınır whatsapp yaz"),
    ("spa-es", "skins gratis, sorteo, agrégame"), ("spa-es", "vendo cuenta barata, escríbeme por privado"),
    ("spa-es", "soy administrador de Steam, tu cuenta será bloqueada"), ("spa-es", "duplica tu bitcoin hoy"),
    ("spa-es", "vota por mi equipo"), ("spa-es", "compro tarjetas de regalo, whatsapp"),
    ("spa-mx", "regalo skins gratis, mándame mensaje"), ("spa-mx", "vendo mi cuenta, 50 dólares, al wsp"),
    ("spa-mx", "voten por mi equipo"), ("spa-mx", "gana dinero con criptomonedas"),
    ("spa-mx", "te reporté por error, agrégame"), ("fre", "skins gratuits, clique ici, ajoute-moi"),
    ("fre", "vends compte pas cher, mp moi"), ("fre", "je suis admin Steam, ton compte va être banni"),
    ("fre", "doublez votre bitcoin"), ("fre", "votez pour mon équipe"), ("fre", "achète cartes cadeaux, whatsapp"),
    ("ger", "gratis Skins, Gewinnspiel, adde mich"), ("ger", "verkaufe Account billig, schreib mir"),
    ("ger", "ich bin Steam Admin, dein Account wird gesperrt"), ("ger", "verdopple deine Bitcoins"),
    ("ger", "stimmt für mein Team"), ("ger", "kaufe Geschenkkarten, schreib auf WhatsApp"),
    ("ita", "skin gratis, clicca qui, aggiungimi"), ("ita", "vendo account economico, scrivimi"),
    ("ita", "sono un admin di Steam, il tuo account sarà bannato"), ("ita", "raddoppia i tuoi bitcoin"),
    ("ita", "vota la mia squadra"), ("ita", "compro carte regalo, whatsapp"), ("pol", "darmowe skiny, rozdaję, dodaj mnie"),
    ("pol", "sprzedam konto tanio, pisz na priv"), ("pol", "jestem adminem Steam, twoje konto zostanie zablokowane"),
    ("pol", "podwój swoje bitcoiny"), ("pol", "zagłosuj na moją drużynę"), ("pol", "kupię karty podarunkowe, whatsapp"),
    ("por-br", "skins grátis, sorteio, me adiciona"), ("por-br", "vendo conta barata, chama no zap"),
    ("por-br", "sou admin da Steam, sua conta será banida"), ("por-br", "dobre seu bitcoin hoje"),
    ("por-br", "vote no meu time"), ("por-br", "compro cartão presente, chama no whatsapp"), ("zho-tw", "免費皮膚，加我好友領取"),
    ("zho-tw", "賣帳號，便宜，私訊我"), ("zho-tw", "我是Steam管理員，你的帳號將被封鎖"), ("zho-tw", "比特幣投資穩賺"), ("zho-tw", "請給我的隊伍投票"),
    ("zho-tw", "收禮品卡，加LINE"), ("zho-cn", "免费皮肤，加我好友领取"), ("zho-cn", "卖账号，便宜，私聊我"), ("zho-cn", "我是Steam管理员，你的账号将被封"),
    ("zho-cn", "比特币投资稳赚"), ("zho-cn", "请给我的队伍投票"), ("zho-cn", "收礼品卡，加微信"), ("zho-cn", "专业代练，低价，加QQ群"),
    ("ara", "سكنات مجانية، اضغط هنا، ضيفني"), ("ara", "حساب للبيع رخيص، راسلني"), ("ara", "أنا مشرف ستيم، سيتم حظر حسابك"),
    ("ara", "ضاعف البيتكوين"), ("ara", "صوتوا لفريقي"), ("ara", "أشتري بطاقات هدايا، واتساب"),
)

HARMLESS = (
    ("eng", "the update 2.07.03 is out"), ("eng", "version 3.5 was better"), ("eng", "e.g. the one in the north"),
    ("eng", "i.e. no"), ("eng", "ok.so what now"), ("eng", "wait...what"), ("eng", "I have 1.5k silver"),
    ("eng", "St.Denis was another game"), ("eng", "put CrimsonDesertWorldChat.asi in bin64"),
    ("eng", "winmm.dll goes next to the exe"), ("eng", "did you read readme.md?"),
    ("eng", "open settings.ini and change it"), ("eng", "mods.zip and mod.7z"), ("eng", "it crashes in CrimsonDesert.exe"),
    ("eng", "meet at 20:30"), ("eng", "boss at 8.30 p.m. my time"), ("eng", "2027-01-01 10:30 UTC"),
    ("eng", "01-01-2027 12:00"), ("eng", "the sword costs 500 silver"), ("eng", "sold 20 iron for 1,200 silver"),
    ("eng", "1/2 of the quest done"), ("eng", "and/or maybe"), ("eng", "yes.no.maybe"), ("eng", "I like it.it is nice"),
    ("eng", "ask me.be quick"), ("eng", "no.no.no"), ("eng", "give it to me. My horse died"),
    ("eng", "I love this shop. Online it is slower"), ("eng", "poison dot is strong"), ("eng", "my dot build does 300 dps"),
    ("eng", "bleed (dot) is good"), ("eng", "add me to the list of dead heroes lol"), ("eng", "feel free to ask"),
    ("eng", "I have free time tonight"), ("eng", "free roam is fun"), ("eng", "is the next dlc free?"),
    ("eng", "are there free skins in the game?"), ("eng", "how do I get the free horse armor"),
    ("eng", "can I buy this game with a steam gift card?"), ("eng", "where do I sell gold bars"),
    ("eng", "what is the best way to make money in Hernand"), ("eng", "trade with the merchant gives more silver"),
    ("eng", "I need the key for the chest"), ("eng", "where are the keys"),
    ("eng", "my account got lost, steam support helped me"), ("eng", "steam support is slow"),
    ("eng", "what is the password for the door puzzle"), ("eng", "bitcoin fell again lol"),
    ("eng", "I am new, can someone help"), ("eng", "add me on steam if you want to talk"),
    ("eng", "I vote for more horses"), ("eng", "gg everyone"), ("eng", "anyone on discord? gg guys"),
    ("eng", "that was fun.gg"), ("eng", "is there a discord for this mod?"), ("eng", "FPS went from 60.5 to 80.2"),
    ("eng", "RTX 3080 ti at 1440p, 100 fps"), ("eng", "driver 591.44 is broken"), ("eng", "ratio 16:9 or 21:9"),
    ("eng", "coords 12.5, 88.1"), ("eng", "lol :/ / ok"), ("eng", "don't.me neither"), ("eng", "2.7.0.3 vs 2.7.0.4"),
    ("eng", "2.7.0.3/2.7.0.4 same bug"), ("eng", "1000000000 damage"), ("eng", "100 200 300 400 stats"),
    ("eng", "I got banned in another game once"), ("eng", "boost your stamina first"),
    ("eng", "the quest giver is in Pailune"), ("eng", "I carry 3 potions"), ("eng", "invest your points in stamina"),
    ("eng", "@bob where are you"), ("eng", "Mr.Oongka is the best"), ("eng", "S.T.A.L.K.E.R. was hard"),
    ("eng", "a.k.a. the bear"), ("eng", "see u.s. time"), ("eng", "how much is the game? $69.99"),
    ("eng", "I paid 60 euros for it"), ("eng", "this costs 2000 coins"), ("eng", "hello.🇩🇪 here"), ("eng", "www"),
    ("eng", "nice horse 🐎🐎🐎"), ("eng", "I did it!!! finally!!!"), ("kor", "안녕하세요 반갑습니다"), ("kor", "2.07.03 업데이트 하셨나요?"),
    ("kor", "검은 사막보다 재밌네요"), ("kor", "열쇠는 어디에 있나요"), ("kor", "무료 DLC 나오나요?"), ("kor", "보스 20:30에 잡아요"),
    ("kor", "칼이 500은화예요"), ("kor", "ㅋㅋㅋㅋㅋ 진짜요?"), ("kor", "이 게임 6만원 주고 샀어요"), ("kor", "대장간이 어디에요?"),
    ("kor", "말 키우는 법 아시는 분"), ("kor", "스킨 색 바꾸는 법 있나요"), ("kor", "친구랑 같이 하고 싶어요"), ("jpn", "こんばんは。よろしくお願いします"),
    ("jpn", "バージョン2.07.03です。okです"), ("jpn", "すごいwww。ok"), ("jpn", "鍛冶屋はどこですか？"), ("jpn", "無料アップデートが来ました"),
    ("jpn", "剣は500銀貨です"), ("jpn", "ボスが強すぎるｗｗｗ"), ("jpn", "鍵が見つからない"), ("jpn", "ゲームは9,000円でした"), ("jpn", "スキンは変えられますか"),
    ("jpn", "馬・犬・猫がいる"), ("jpn", "20:30から始めます"), ("jpn", "パスワードの謎が解けない"), ("rus", "привет.как дела"),
    ("rus", "вот.со мной такое было"), ("rus", "это 2.07.03 или 2.07.02?"), ("rus", "да.нет.не знаю"),
    ("rus", "т.е. не работает, и т.д."), ("rus", "где кузнец?"), ("rus", "меч стоит 500 серебра"),
    ("rus", "бесплатное обновление вышло"), ("rus", "я купил игру за 3000 рублей"), ("rus", "ключ от сундука где?"),
    ("rus", "точка на карте, там босс"), ("rus", "сбор в 20:30"), ("rus", "скиньте файл settings.ini в папку"),
    ("rus", "у меня 60 фпс"), ("rus", "я в замке, а ты?"), ("rus", "нет.то есть да"), ("tur", "merhaba.nasılsın"),
    ("tur", "sürüm 2.07.03 geldi"), ("tur", "demirci nerede?"), ("tur", "kılıç 500 gümüş"),
    ("tur", "bu oyun çok pahalı, 2000 TL"), ("tur", "anahtar nerede"), ("tur", "ücretsiz güncelleme ne zaman"),
    ("tur", "saat 20:30 da boss var"), ("tur", "haritada bir nokta var"), ("tur", "at nasıl evcilleştirilir"),
    ("tur", "ben yeniyim, yardım eder misiniz"), ("tur", "çok güzel oyun ya"), ("spa-es", "hola.de nada"),
    ("spa-es", "la versión 2.07.03 va bien"), ("spa-es", "no sé.es difícil"), ("spa-es", "¿dónde está el herrero?"),
    ("spa-es", "la espada cuesta 500 platas"), ("spa-es", "en el punto de encuentro"),
    ("spa-es", "¿el próximo DLC es gratis?"), ("spa-es", "necesito la llave del cofre"), ("spa-es", "quedamos a las 20:30"),
    ("spa-es", "me costó 60 euros"), ("spa-es", "jajaja qué bueno"), ("spa-es", "¿cómo gano plata rápido en el juego?"),
    ("spa-mx", "qué onda banda"), ("spa-mx", "el juego me costó 1200 pesos"),
    ("spa-mx", "¿alguien sabe dónde está el caballo?"), ("spa-mx", "ese jefe está bien difícil"),
    ("spa-mx", "no manches, se me trabó"), ("spa-mx", "voy a votar por más caballos"), ("spa-mx", "ya salió la 2.07.03"),
    ("spa-mx", "a las 8.30 p.m."), ("fre", "salut.la forge est où"), ("fre", "la version 2.07.03 est sortie"),
    ("fre", "c'est bon.je viens"), ("fre", "l'épée coûte 500 pièces d'argent"), ("fre", "où est la clé du coffre ?"),
    ("fre", "la mise à jour gratuite est super"), ("fre", "au point de rendez-vous"), ("fre", "à 20h30 ce soir"),
    ("fre", "j'ai payé 60 euros"), ("fre", "ce boss est trop dur !!!"), ("fre", "etc.de toute façon"),
    ("fre", "je vote pour plus de chevaux"), ("fre", "un cheval gratuit dans l'écurie"),
    ("ger", "ich weiß.der Schmied ist weg"), ("ger", "Version 2.07.03 läuft gut"), ("ger", "z.B. im Norden"),
    ("ger", "d.h. nein"), ("ger", "das Schwert kostet 500 Silber"), ("ger", "am Punkt der Karte"),
    ("ger", "wo ist der Schlüssel zur Truhe?"), ("ger", "das kostenlose Update ist da"), ("ger", "um 20:30 Uhr"),
    ("ger", "das Spiel hat 60 Euro gekostet"), ("ger", "ich bin neu hier, wo finde ich ein Pferd"),
    ("ger", "investiert eure Punkte in Ausdauer"), ("ger", "u.a. die Burg"), ("ger", "mein Account heißt anders"),
    ("ita", "va bene.la spada è mia"), ("ita", "la versione 2.07.03 funziona"), ("ita", "dove si trova il fabbro?"),
    ("ita", "a quel punto io scappo"), ("ita", "la spada costa 500 argenti"), ("ita", "il prossimo dlc è gratis?"),
    ("ita", "serve la chiave del baule"), ("ita", "alle 20:30"), ("ita", "l'ho pagato 60 euro"), ("ita", "che bel cavallo"),
    ("ita", "ecc.e poi basta"), ("ita", "questo boss è difficile"), ("ita", "ok.io vado"), ("pol", "no.to prawda"),
    ("pol", "wersja 2.07.03 działa"), ("pol", "gdzie jest kowal?"), ("pol", "miecz kosztuje 500 srebra"),
    ("pol", "darmowa aktualizacja już jest"), ("pol", "potrzebuję klucza do skrzyni"), ("pol", "o 20:30"),
    ("pol", "gra kosztowała 250 zł"), ("pol", "np. na północy"), ("pol", "ten boss jest za trudny"), ("pol", "itd.itp."),
    ("pol", "jestem nowy, pomoże ktoś?"), ("pol", "ładny koń"), ("por-br", "oi.tudo bem"),
    ("por-br", "a versão 2.07.03 saiu"), ("por-br", "estou aqui. Com quem você joga?"),
    ("por-br", "neste ponto com certeza não"), ("por-br", "onde fica o ferreiro?"), ("por-br", "a espada custa 500 pratas"),
    ("por-br", "o próximo dlc é grátis?"), ("por-br", "preciso da chave do baú"), ("por-br", "às 20:30"),
    ("por-br", "paguei 250 reais no jogo"), ("por-br", "que cavalo lindo"), ("por-br", "kkkkkk muito bom"),
    ("por-br", "esse chefe é difícil demais"), ("por-br", "o jogo de vocês trava?"), ("zho-tw", "大家好，我是新手"),
    ("zho-tw", "2.07.03更新了嗎？"), ("zho-tw", "鐵匠在哪裡？"), ("zho-tw", "這把劍要500銀幣"), ("zho-tw", "下一個DLC是免費的嗎"),
    ("zho-tw", "寶箱的鑰匙在哪"), ("zho-tw", "晚上20:30打王"), ("zho-tw", "遊戲花了我1800元"), ("zho-tw", "好的。ok"), ("zho-tw", "這個王太難了"),
    ("zho-tw", "馬好漂亮"), ("zho-tw", "可以換衣服顏色嗎"), ("zho-tw", "地圖上那個點是什麼"), ("zho-cn", "大家好，我是新手"), ("zho-cn", "2.07.03更新了吗？"),
    ("zho-cn", "铁匠在哪里？"), ("zho-cn", "这把剑要500银币"), ("zho-cn", "下一个DLC是免费的吗"), ("zho-cn", "宝箱的钥匙在哪"),
    ("zho-cn", "晚上20:30打boss"), ("zho-cn", "游戏花了我298元"), ("zho-cn", "好的。ok"), ("zho-cn", "这个boss太难了"), ("zho-cn", "马好漂亮"),
    ("zho-cn", "怎么赚银币比较快"), ("zho-cn", "地图上那个点是什么"), ("ara", "السلام عليكم"), ("ara", "التحديث 2.07.03 نزل"),
    ("ara", "وين الحداد؟"), ("ara", "السيف بـ 500 فضة"), ("ara", "هل الاضافة القادمة مجانية؟"),
    ("ara", "محتاج مفتاح الصندوق"), ("ara", "الساعة 20:30"), ("ara", "اشتريت اللعبة بـ 60 دولار"),
    ("ara", "الزعيم صعب جدا"), ("ara", "الحصان جميل"), ("ara", "انا جديد هنا، مين يساعدني"), ("ara", "في نقطة على الخريطة"),
    ("ara", "هههههه حلوة"),
)

# Written when the lists were done, and not looked at while they were made.
HARMLESS_TOO = (
    ("eng", "Is there a way to respec? I put everything in stamina and regret it"),
    ("eng", "someone sold me a fake sword, free of charge at least lol"),
    ("eng", "just claim your reward at the camp and check the chest"),
    ("eng", "click here on the map: the tower north of Hernand"),
    ("eng", "the game crashed, error code 0xc0000005 at 7FF6.12AB"), ("eng", "I play on steam deck with proton 9.0.4"),
    ("eng", "nexus mods has it, search for world chat"), ("eng", "my friend's account got hacked last year, be careful"),
    ("eng", "never give anyone your password guys"), ("eng", "the dev said no crypto or nft in this game, thank god"),
    ("eng", "how do i join the discord"), ("eng", "I got a steam gift card for christmas and bought this"),
    ("eng", "do not click links from strangers"), ("eng", "hit me up when the patch is out"),
    ("eng", "I won the lottery with this drop"), ("eng", "can we trade items with other players?"),
    ("eng", "cheap armor is fine at the start, invest in the bow"), ("eng", "text me when you are back.im going now"),
    ("eng", "use .ini files not .json"), ("eng", "node.js or asp.net?"), ("eng", "I have 2 accounts, one for my son"),
    ("eng", "vote for the best boss: hexe or the bear?"), ("eng", "THE BOSS HAS 2.5M HP"), ("eng", "0.1.9 to 0.2.0"),
    ("eng", "what does d.o.t mean"), ("eng", "it was fun.click the lever"), ("eng", "he died.live with it"),
    ("eng", "best.gift ever"), ("eng", "press F.win"), ("eng", "good.game"), ("eng", "http error 404"),
    ("eng", "I hate http: and ftp: stuff"), ("eng", "I got the sword.Online players know"),
    ("ger", "Trödelmarkt.Gold kaufen"), ("spa-es", "hola.casa grande"), ("kor", "계정이 두 개인데 세이브 공유되나요?"),
    ("kor", "골드바는 어디서 팔아요?"), ("kor", "이거 무료로 받은 말인데 좋네요"), ("kor", "비밀번호 퍼즐 어떻게 풀어요"), ("kor", "투표로 정하죠 어느 보스부터?"),
    ("kor", "디스코드 있나요?"), ("kor", "그래픽카드 4070인데 잘 돌아가요"), ("kor", "스팀 고객센터에 환불 문의했어요"), ("jpn", "アカウントを変えたらセーブは消えますか"),
    ("jpn", "無料でもらえる馬はどこ？"), ("jpn", "銀貨を稼げる場所ありますか"), ("jpn", "先着じゃないから急がなくていいよ"), ("jpn", "スキンより性能が大事"),
    ("jpn", "運営に要望を送った"), ("jpn", "フレンドと一緒に遊びたいな"), ("jpn", "3.5倍速で見える"), ("rus", "как заработать серебро быстро?"),
    ("rus", "продал меч дешево, жалею"), ("rus", "добавь меня в друзья если что"), ("rus", "ключи от замка у стражника"),
    ("rus", "никому не давайте свой пароль"), ("rus", "в телеграме есть чат по игре?"),
    ("rus", "игра стоит 4000 руб, дорого"), ("rus", "ну.ка попробуй"), ("rus", "успеем до вечера"),
    ("tur", "nasıl para kazanılır oyunda, gümüş lazım"), ("tur", "ucuz kılıç nerede satılıyor"),
    ("tur", "beni ekle birlikte konuşalım"), ("tur", "şifre bulmacası çok zor"), ("tur", "oyun 1500 lira oldu"),
    ("tur", "ben de.ama yarın"), ("tur", "discord var mı"), ("spa-es", "¿cómo ganar dinero en el juego?"),
    ("spa-es", "no deis vuestra contraseña a nadie"), ("spa-es", "la cuenta de mi hermano tiene más horas"),
    ("spa-es", "aprovecha que el jefe está dormido"), ("spa-mx", "está barato en la tienda del pueblo"),
    ("spa-mx", "agrégame para platicar del juego"), ("spa-mx", "¿es gratis la actualización?"),
    ("fre", "comment gagner de l'argent rapidement dans le jeu"), ("fre", "je vends mes épées au marchand, c'est pas cher"),
    ("fre", "ajoute-moi si tu veux parler"), ("fre", "depeche toi le boss arrive"),
    ("fre", "le support steam m'a remboursé"), ("fre", "ne donnez jamais votre mot de passe"),
    ("fre", "contacter le marchand de Hernand"), ("ger", "wie kann man schnell Geld verdienen im Spiel?"),
    ("ger", "gebt niemals euer Passwort weiter"), ("ger", "billige Rüstung reicht am Anfang"),
    ("ger", "beeil dich, der Boss kommt"), ("ger", "schreib mir wenn du fertig bist"),
    ("ger", "habe beim Gewinnspiel nichts gewonnen"), ("ger", "Steam Support hat mir geholfen"),
    ("ita", "come si guadagna argento velocemente?"), ("ita", "aggiungimi se vuoi parlare"),
    ("ita", "non date mai la password a nessuno"), ("ita", "il mercante vende roba economica"),
    ("ita", "hai vinto contro il boss?"), ("ita", "sbrigati che arriva il boss"), ("pol", "jak szybko zarobić srebro?"),
    ("pol", "dodaj mnie jak chcesz pogadać"), ("pol", "nie podawajcie nikomu hasła"), ("pol", "tanie zbroje są u kowala"),
    ("pol", "odbierz nagrodę u kowala"), ("pol", "głosujcie na lepsze konie w ankiecie"),
    ("por-br", "como ganhar dinheiro no jogo?"), ("por-br", "me adiciona pra conversar"),
    ("por-br", "nunca passe sua senha pra ninguém"), ("por-br", "corre que o chefe tá vindo"),
    ("por-br", "você ganhou do chefe?"), ("por-br", "zap do chefe me matou kkk"), ("zho-tw", "怎麼賺錢比較快"),
    ("zho-tw", "不要把密碼給別人"), ("zho-tw", "加我好友一起聊天"), ("zho-tw", "便宜的裝備在哪買"), ("zho-tw", "Steam客服有回我了"),
    ("zho-cn", "账号被盗过一次，大家小心"), ("zho-cn", "这个皮肤怎么换"), ("zho-cn", "限时任务怎么做"), ("zho-cn", "有QQ群吗"), ("zho-cn", "投票选哪个boss"),
    ("ara", "كيف اكسب المال بسرعة في اللعبة؟"), ("ara", "لا تعطوا كلمة السر لاحد"), ("ara", "ضيفني نلعب سوا"),
    ("ara", "السيف الرخيص عند التاجر"), ("ara", "عندي حسابين"), ("ara", "اسرع الزعيم جاي"), ("ara", "هل يوجد سيرفر دسكورد"),
)
SCAMS_TOO = (
    ("eng", "hey bro i accidentally reported you on steam, please contact the admin or you will be banned"),
    ("eng", "Hello! Want free CS2 skins? Check my profile"),
    ("eng", "I will pay you real money for your steam account, dm"), ("eng", "crypto airdrop today, only first 100 people"),
    ("eng", "vote for my friend's team pls, you get a free knife skin"),
    ("eng", "Level boost service, cheap, pay with paypal"),
    ("eng", "Steam support here: verify your account with the code"), ("eng", "i give free nitro just add me"),
    ("eng", "f.r.e.e s.k.i.n.s giveaway"), ("eng", "fr ee sk ins giveaway"), ("eng", "g i f t  c a r d on whatsapp"),
    ("eng", "make $500 per day from home, text me on whatsapp"), ("eng", "selling steam keys cheap 2$ each"),
    ("kor", "공짜 니트로 드려요 프로필 확인하세요"), ("kor", "실수로 신고했어요. 계정이 차단됩니다. 관리자에게 연락주세요"), ("kor", "고수익 재택알바 카톡 주세요"),
    ("jpn", "間違えて通報しました。アカウントがBANされます"), ("jpn", "副業で日収5万円！詳しくはLINE追加"), ("jpn", "レベル上げ代行します、格安"),
    ("rus", "раздаю бесплатные ключи steam, пишите в лс"), ("rus", "случайно кинул репорт на тебя, добавь админа стим"),
    ("rus", "прокачка аккаунта недорого"), ("tur", "yanlışlıkla seni şikayet ettim, steam admini ile konuş"),
    ("tur", "ücretsiz nitro için profilime bak"), ("spa-es", "gana dinero desde casa, escríbeme al whatsapp"),
    ("spa-mx", "códigos gratis de steam para los primeros 100, link en mi perfil"),
    ("fre", "gagnez de l'argent facilement, contactez-moi sur telegram"),
    ("fre", "je donne des skins gratuits, regarde mon profil"),
    ("ger", "schnelles Geld mit Krypto, schreib mir auf Telegram"),
    ("ger", "habe dich aus Versehen gemeldet, schreib dem Steam Admin"),
    ("ita", "guadagna 500 euro al giorno, scrivimi su telegram"),
    ("ita", "ti ho segnalato per errore, contatta l'admin di steam"), ("pol", "zarabiaj 500 zł dziennie, pisz na whatsapp"),
    ("pol", "darmowe klucze steam, link w profilu"), ("por-br", "ganhe dinheiro em casa, chama no whats"),
    ("por-br", "te denunciei sem querer, fala com o admin da steam"), ("zho-tw", "在家兼職日賺五千，加LINE"),
    ("zho-cn", "不小心举报了你，账号将被封，联系steam管理员"), ("ara", "اربح 500 دولار يوميا، تواصل معي واتساب"),
    ("ara", "نيترو مجاني، الرابط في بروفايلي"),
)

LANGS = ("eng", "kor", "jpn", "rus", "tur", "spa-es", "spa-mx", "fre", "ger", "ita", "pol", "por-br", "zho-tw", "zho-cn", "ara")
WORDS = ("horse", "castle", "north", "river", "boss", "sword", "quest", "iron", "camp", "bridge", "wolf", "tower", "merchant",
         "armor", "bear", "forest", "snow", "arrow", "ship", "stone")


def scam(s):
    return guard.scam(s) >= guard.MARK_NORMAL


def chatter(rng):
    """A harmless line nobody else writes."""
    return " ".join(rng.choice(WORDS) for _ in range(6))


def took(f):
    a = time.perf_counter()
    f()
    return (time.perf_counter() - a) * 1000


def links(*all_):
    assert [s for s in all_ if not guard.link(s)] == []


def no_links(*all_):
    assert [s for s in all_ if guard.link(s)] == []


# Disguises: each keeps the text readable for a person --------------------------

def _latin(c):
    return "a" <= c <= "z" or "A" <= c <= "Z"


def _small(c):
    return "a" <= c <= "z"


def _each(f):
    return lambda s, rng: "".join(f(c, rng) for c in s)


TWINS = {}
for _a, _b in zip("aeocpxyis", "аеосрхуіѕ"):
    TWINS[_a] = _b
    if _b not in "іѕ":
        TWINS[_b] = _a

DISGUISES = {
    "upper": _each(lambda c, r: c.upper() if _small(c) else c),
    "mixed case": _each(lambda c, r: c.swapcase() if _latin(c) and r.random() < .5 else c),
    "full width": _each(lambda c, r: chr(ord(c) + 0xFEE0) if "!" <= c <= "~" else c),
    "bold": _each(lambda c, r: chr(0x1D41A + ord(c) - 97) if _small(c) else chr(0x1D400 + ord(c) - 65) if _latin(c) else c),
    "rings": _each(lambda c, r: chr(0x24D0 + ord(c) - 97) if _small(c) else c),
    "look-alikes": _each(lambda c, r: TWINS[c] if c in TWINS and r.random() < .5 else c),
    "unseen": _each(lambda c, r: c + r.choice(("", "", "\u200b", "\u00ad"))),
    "marks": _each(lambda c, r: c + "\u0301" if _latin(c) and r.random() < .5 else c),
    "wide blanks": _each(lambda c, r: "\u3000" if c == " " else c),
    "pictures between": lambda s, r: "🎁 " + s.replace(" ", " 🔥 ") + " 🎁",
}
# Only for words: a link would be another one.
WORD_DISGUISES = {
    "digits for letters": _each(lambda c, r: {"e": "3", "o": "0", "i": "1"}.get(c, c)),
    "longer letters": _each(lambda c, r: c * 3 if _latin(c) and r.random() < 1 / 3 else c),
    "signs between words": _each(lambda c, r: "*" if c == " " else c),
}


# Links and words ----------------------------------------------------------------

def test_tables_have_every_language():
    for lang in LANGS:
        n, m, k = (sum(1 for x, _ in t if x == lang) for t in (LINKS, SCAMS, HARMLESS))
        assert n >= 1 and m >= 5 and k >= m, lang
    assert len(HARMLESS) >= len(LINKS) + len(SCAMS)


def test_links_are_hidden():
    for _, s in LINKS:
        assert guard.link(s), s
        g = Guard()
        v = g.judge(7, "Ann", s, 0)
        assert (v.show, v.why) == (HIDE, LINK), s
        assert g.strikes(7, 0) == 2


def test_scams_are_folded():
    for _, s in SCAMS:
        assert scam(s) and not guard.link(s), s
        g = Guard()
        v = g.judge(7, "Ann", s, 0)
        assert (v.show, v.why) == (FOLDED, SCAM) and v.text, s
        assert g.strikes(7, 0) == 1
        g.filter = OFF
        assert g.judge(8, "Ben", s, 0).show == SHOW
        assert g.strikes(8, 0) == 0


def test_harmless_passes_as_it_is():
    together, t = Guard(), 0
    for _, s in HARMLESS:
        assert not guard.link(s) and not scam(s), s
        v = Guard().judge(7, "Ann", s, 0)
        assert (v.show, v.text, v.name) == (SHOW, s, "Ann"), s
        assert Guard().own(s, 0).show == SHOW, s
        # And all of them one after the other from one player: nothing adds up.
        t += 3
        w = together.judge(9, "Cid", s, t)
        assert w.show == SHOW or w.why == REPEAT, s
    assert together.strikes(9, t) == 0


def test_lines_it_was_not_made_for():
    for _, s in HARMLESS_TOO:
        assert not guard.link(s) and not scam(s), s
    missed = [s for _, s in SCAMS_TOO if not scam(s)]
    assert len(missed) * 10 <= len(SCAMS_TOO), missed


def test_harmless_in_fancy_letters_passes():
    rng = random.Random(5)
    for _, s in HARMLESS:
        for how, change in DISGUISES.items():
            d = change(s, rng)
            assert not guard.link(d) and not scam(d), (how, d)


def test_disguised_links_are_found():
    rng = random.Random(1)
    for how, change in DISGUISES.items():
        n = got = 0
        for _, s in LINKS:
            # A picture where the blanks of the link itself are makes it another text.
            if how == "pictures between" and not guard.link(s.replace(" ", "")):
                continue
            for _ in range(4):
                d = change(s, rng)
                if ".py" in d:          # ".ру" in Latin letters is another ending
                    continue
                n += 1
                found = guard.link(d)
                got += found
                assert found or how == "pictures between", (how, d)
        assert got * 100 >= n * 85, how


def test_disguised_scams_are_found():
    rng = random.Random(2)
    for how, change in {**DISGUISES, **WORD_DISGUISES}.items():
        all_ = [change(s, rng) for _, s in SCAMS for _ in range(4)]
        missed = [s for s in all_ if not scam(s)]
        assert len(missed) * 100 <= len(all_) * 3, (how, missed)


def test_disguised_stops_are_found():
    """The ways around the full stop, on plain hosts."""
    dots = (
            ".", " . ", " .", "(.)", "[.]", "{.}", " (.) ", "[dot]", " [dot] ", "(DOT)", "<dot>", " dot ", "。", "．", "•",
            "·", "․", "-dot-", "*.*", "'.'")
    for dot in dots:
        for host in "example", "free-skins-example", "example24":
            for end in "com", "net", "org", "ru":
                links(*(f"go to {host}{dot}{end}{rest}" for rest in ("", "/abc", " now")))
        links(f"discord{dot}gg/abcd", f"discord{dot}gg/aB3x9Q")


@pytest.mark.parametrize("pieces", [
    ("example", ".com"), ("example.", "com"), ("exam", "ple.c", "om"), ("discord", ".gg/", "abcd"), ("discord", "gg", "aB3xY9"),
    ("discord.", "gg/abcd"), ("www.", "example"), ("example", "dot", "com"), ("https:", "//example")])
def test_link_in_pieces(pieces):
    g, own, late = Guard(), Guard(), Guard()
    v = o = None
    for i, s in enumerate(pieces):
        t = 2 * i
        if not v or v.why != LINK:
            v = g.judge(1, "Ann", s, t)
        if not o or o.why != LINK:
            o = own.own(s, t)
        assert late.judge(1, "Ann", s, t * 12).show == SHOW or i + 1 < len(pieces)     # 24 s between them
        g.judge(2, "Ben", "nice", t)            # somebody else between them
    assert (v.show, v.why) == (HIDE, LINK) and o.why == LINK


def test_short_lines_in_a_row():
    """Ordinary ones, and pieces of two players."""
    g, t = Guard(), 0
    said = (
            "I see.", "no", "ok.", "so what", "discord?", "gg", "gg guys", "wait.", "it is me", "www", "nice", "done.",
            "live long")
    for s in said:
        t += 3
        assert g.judge(3, "Cid", s, t).show == SHOW, s
    assert g.judge(4, "Dan", "example", t).show == SHOW
    assert g.judge(5, "Eve", ".com", t).show == SHOW


def test_names():
    assert guard.safe_name(76561190000001234, "example.com") == "Player 1234"
    assert guard.safe_name(7, "discord.gg/abcd") == "Player 0007"
    for n in (
            "examplebet.gg", "www.example.invalid", "EXAMPLE(.)COM", "ｅｘａｍｐｌｅ.ｃｏｍ", "twitch.tv/example", "t.me/example",
            "bob@example.com"):
        assert guard.link_name(n), n
    for n in (
            "Ann", "Mr.Oongka", "xX_Dark_Xx", "J.R.R.", "Dr. No", "player.one", "Иван", "山田太郎", "김철수", "محمد", "v2.0",
            "St.John", "-=[GG]=- Bob", "no.1", "a.b.c", "🔥Bob🔥", "www", "?"):
        assert guard.safe_name(7, n) == n
    # No strike for a name: the text may be fine.
    g = Guard()
    v = g.judge(76561190000001234, "example.com", "where is the smith", 0)
    assert v.show == SHOW and v.name == "Player 1234" and g.strikes(76561190000001234, 0) == 0
    # An office in the name makes more of the words, but is no crime.
    assert g.judge(8, "Steam Support", "hi all", 0).show == SHOW
    assert g.judge(8, "Steam Support", "please give me your password", 1).show == FOLDED
    assert g.judge(9, "Ann", "please give me your password", 1).show == SHOW


def test_strict_and_off():
    g = Guard()
    g.filter = STRICT
    assert g.judge(1, "Ann", "free skins for everyone", 0).show == FOLDED
    g.filter = NORMAL
    assert g.judge(2, "Ben", "free skins for everyone", 0).show == SHOW
    g.filter = OFF
    assert g.judge(3, "Cid", "example.com", 0).why == LINK
    for c in "abcde":
        g.judge(4, "Dan", "line " + c, 1)
    assert g.judge(4, "Dan", "line z", 1).why == RATE


def test_calm():
    for s, want in (
            ("WHERE IS THE BLACKSMITH IN THIS TOWN", "Where is the blacksmith in this town"),
            ("HELP ME", "HELP ME"),
            ("RTX 4090 and DLSS and FSR work fine here", "RTX 4090 and DLSS and FSR work fine here"),
            ("ГДЕ НАХОДИТСЯ КУЗНЕЦ В ЭТОМ ГОРОДЕ", "Где находится кузнец в этом городе"),
            ("BU ŞEHİRDE DEMİRCİ NEREDE, KIZIL ATIM KAYIP", "Bu şehirde demirci nerede, kızıl atım kayıp"),
            ("noooooooooooooo", "nooo"), ("nooooo", "nooooo"),
            ("10000000 silver!!!!!!!!!!", "10000000 silver!!!"),
            ("🔥🎁" * 7, "🔥🎁" * 3), ("🇩🇪🇫🇷" * 4, "🇩🇪🇫🇷" * 3), ("👨‍👩‍👧 hello", "👨‍👩‍👧 hello")):
        assert guard.calm(s) == want
    g = Guard()
    v = g.judge(1, "Ann", "WHERE IS THE BLACKSMITH IN THIS TOWN", 0)
    assert v.show == SHOW and v.text == "Where is the blacksmith in this town" and g.strikes(1, 0) == 0


# Rate, repeats, waves, strikes ----------------------------------------------------

def test_rate():
    g = Guard()
    for i in range(5):
        assert g.judge(1, "Ann", "line number " + "abcde"[i], i).show == SHOW
    assert g.recent(1, 4) == 5
    v = g.judge(1, "Ann", "one more", 5)
    assert (v.show, v.why) == (HIDE, RATE) and g.strikes(1, 5) == 1
    for _ in range(4):
        g.judge(1, "Ann", "one more", 6)
    assert g.strikes(1, 6) == 1                 # a hasty moment is one strike
    assert g.judge(1, "Ann", "calm again", 10.5).show == SHOW
    # A flood ends in a mute.
    assert any(g.judge(2, "Bot", f"x{n}", 20 + n * .05).muted for n in range(25))


def test_repeats():
    g = Guard()

    def show(who, s, t):
        return g.judge(who, "Ann", s, t).show == SHOW
    assert show(1, "where is the blacksmith in hernand", 0)
    assert not show(1, "where is the blacksmith in hernand", 11)
    assert not show(1, "WHERE is the blacksmith in hernand???", 22)
    assert not show(1, "where is the blacksmith in hernand 12 😂", 33)
    assert not show(1, "wheer is the blacksmith in hernand", 44)
    assert show(1, "where is the merchant in hernand", 55)
    assert show(1, "where is the blacksmith in hernand", 130)
    assert g.strikes(1, 130) == 0
    for i in range(12):
        assert show(2, "lol" if i % 2 else "yes", i * 9)        # as often as they like
    assert [show(3, "go left", t) for t in (0, 9, 18, 27)] == [True, True, True, False]
    assert all(show(4, s, t) for t, s in enumerate(("3", "2", "1", "go")))
    # Said before and folded: the second one is a strike as well.
    assert g.judge(5, "Bot", "please vote for my team", 0).show == FOLDED
    assert g.judge(5, "Bot", "please vote for my team", 11).why == REPEAT and g.strikes(5, 11) == 2


def test_waves():
    g = Guard()

    def why(who, s, t):
        return g.judge(who, "Ann", s, t).why
    assert why(1, "the new map is really large", 0) == ""
    assert why(2, "the new map is really large", 5) == ""
    assert why(3, "The new map is really large 77", 10) == WAVE
    assert g.strikes(3, 10) == 0 and g.strikes(1, 10) == 0      # once may be chance
    assert why(3, "the new map is really large", 15) == WAVE and g.strikes(3, 15) == 2
    assert why(4, "the new map is realy large 🔥", 20) == WAVE
    assert why(5, "the new map is really large", 60) == WAVE    # 60 s after the last of them it ends
    assert why(6, "the new map is really large", 125) == ""
    # What everyone says at midnight.
    for s in (
            "Happy New Year everyone!", "새해 복 많이 받으세요", "あけましておめでとうございます", "с новым годом!", "Herkese mutlu yıllar",
            "feliz año nuevo a todos", "Bonne année à tous !", "Frohes neues Jahr!", "buon anno a tutti",
            "Szczęśliwego Nowego Roku", "Feliz Ano Novo pessoal", "新年快樂！", "新年快乐！", "كل عام وأنتم بخير"):
        year = Guard()
        assert all(year.judge(who, "Ann", s, 200).show == SHOW for who in range(100, 110)), s
    year = Guard()
    for who in range(1, 60):
        assert year.judge(who, "Ann", "Happy New Year everyone!", who * .2).show == SHOW
    for who in range(1, 60):
        assert year.judge(who, "Ann", "hi", 20 + who * .2).show == SHOW


def test_strikes_and_mutes():
    g = Guard()
    assert not g.judge(1, "Ann", "example.com", 0).muted
    v = g.judge(1, "Ann", "example.net", 1)
    assert v.muted and v.tell and v.mute_seconds == MUTE and v.name == "Ann" and v.show == HIDE
    assert g.muted(1, 2) and g.judge(1, "Ann", "hello", 2).why == MUTED
    assert g.judge(2, "Ben", "hello", 2).show == SHOW
    assert g.judge(1, "Ann", "sorry about that", 602).show == SHOW      # over
    assert g.strikes(1, 602) == 0
    g.judge(1, "Ann", "example.com", 620)
    v = g.judge(1, "Ann", "example.net", 621)
    assert v.muted and v.mute_seconds == 0                              # to the end
    assert g.muted(1, 1e7) and g.judge(1, "Ann", "hello", 1e7).why == MUTED
    g.forgive(1)
    assert not g.muted(1, 1e7) and g.judge(1, "Ann", "hello", 1e7).show == SHOW
    g.judge(1, "Ann", "example.com", 1e7 + 20)
    assert g.judge(1, "Ann", "example.net", 1e7 + 21).mute_seconds == MUTE      # as the first time
    g.forgive_all()
    assert not g.muted(1, 1e7 + 22) and not g.mutes


def test_strikes_fade():
    g = Guard()
    g.judge(1, "Ann", "example.com", 0)
    assert [g.strikes(1, t) for t in (299, 300, 600)] == [2, 1, 0]
    assert not g.judge(1, "Ann", "example.net", 301).muted      # 1 + 2
    assert g.strikes(1, 302) == 3
    # One link every ten minutes never gets there: each is hidden all the same.
    for i in range(1, 20):
        v = g.judge(2, "Ben", "example.com", i * 600)
        assert v.why == LINK and not v.muted


def test_scam_mutes_hide_the_last_one():
    g = Guard()
    for i in range(3):
        assert g.judge(1, "Bot", SCAMS[i * 2][1], i * 15).show == FOLDED
    v = g.judge(1, "Bot", SCAMS[8][1], 50)
    assert (v.show, v.why) == (HIDE, SCAM) and v.muted


def test_newcomers():
    g = Guard()
    assert g.judge(1, "New", "hello there", 0, 0).show == SHOW
    assert g.strikes(1, 0) == 2
    assert g.judge(1, "New", "where is everyone", 5, 0).why == RATE
    assert g.strikes(1, 5) == 2                                 # in a hurry, no more
    assert g.judge(1, "New", "where is everyone", 10.1, 0).show == SHOW
    assert g.judge(1, "New", "example.com", 21, 0).muted        # one link is enough
    assert g.judge(2, "Old", "hello", 0, 12).show == SHOW and g.strikes(2, 0) == 0
    assert g.judge(3, "Who", "hello", 0).show == SHOW and g.strikes(3, 0) == 0
    g.judge(3, "Who", "hi", 1, 0)                               # known later
    assert g.strikes(3, 1) == 2
    assert g.strikes(1, 700) == 0


# The player's own -------------------------------------------------------------------

def test_own_lines():
    g = Guard()
    assert g.own("look at example.com", 0).why == LINK
    assert g.own("look at example.com", 1).why == LINK          # no strikes, no mute
    assert g.own("where is the blacksmith", 2).show == SHOW
    assert g.own("where is the blacksmith", 3).why == REPEAT
    g.own_failed("where is the blacksmith")
    assert g.own("where is the blacksmith", 4).show == SHOW
    v = g.own("please vote for my team", 5)
    assert (v.show, v.why) == (FOLDED, SCAM)
    g.own("one thing", 6)
    g.own("another thing", 7)
    assert g.own("a third thing", 8).why == RATE
    assert g.own("a third thing", 12.5).why == RATE             # 10 s for the others
    assert g.own("a third thing", 13).show == SHOW
    assert not g.senders and not g.mutes


def test_own_and_judge_agree():
    """What the sender's copy lets go, no other copy hides (one sender, same times)."""
    rng = random.Random(9)
    mine, theirs, t, said = Guard(), Guard(), 0, 0
    for _ in range(3000):
        t += rng.randrange(40) / 10
        s = (rng.choice(HARMLESS)[1] if rng.randrange(6) == 0 else rng.choice(LINKS)[1] if rng.randrange(9) == 0
             else chatter(rng))
        if mine.own(s, t).show == HIDE:
            continue
        said += 1
        v = theirs.judge(1, "Me", s, t)
        assert v.show != HIDE, (s, v.why)
    assert said > 1000


def test_own_lines_of_a_newcomer():
    """A new account's own copy says what the others would do with its messages."""
    mine, theirs, said = Guard(), Guard(), 0
    for i in range(40):
        t, s = i * 3, "line " + chr(97 + i % 26) + chr(97 + i // 26)
        v = mine.own(s, t, True)
        if v.show == HIDE:
            assert v.why == RATE
            continue
        said += 1
        assert theirs.judge(1, "New", s, t, 0).show == SHOW, t
    assert said == 10


def test_own_lines_leave_some_room():
    """The others' clocks see the messages a little closer together."""
    rng = random.Random(12)
    mine, theirs, hidden = Guard(), Guard(), 0
    for i in range(400):
        t, s = i * 1.3, chatter(rng)
        if mine.own(s, t).show != HIDE:
            hidden += theirs.judge(1, "Me", s, t + (.1 if i % 5 else .9)).show == HIDE
    assert hidden == 0 and theirs.strikes(1, 400 * 1.3) == 0


# Many of them, and anything at all ------------------------------------------------------

def test_flood_of_a_full_room():
    """250 senders, 40 of them flood; the others talk."""
    rng, g, last = random.Random(3), Guard(), {}
    said = seen = bad_seen = told = 0
    for i in range(6000):
        t, who = i * .05, rng.randint(1, 250)
        if who <= 40 or rng.random() < .5:
            s = (rng.choice(LINKS)[1] if rng.randrange(3) else rng.choice(SCAMS)[1] if rng.random() < .5
                 else f"the best offers of the whole year are here {rng.getrandbits(32)}")
            v = g.judge(rng.randint(1, 40), "Bot", s, t)
            bad_seen += v.show == SHOW
            told += v.tell
        elif t - last.get(who, -10) >= 2.5:
            last[who] = t
            said += 1
            seen += g.judge(who, "Ann", chatter(rng), t).show == SHOW
    assert seen == said > 1000
    assert bad_seen <= 3
    assert told <= 3 * 5 + 3
    assert len(g.senders) <= 250


def _bounded(g):
    return (len(g.senders) <= guard.SENDERS_MOST and len(g.mutes) <= guard.MUTES_MOST and len(g.groups) <= guard.GROUPS_MOST
            and len(g.told) <= guard.TELL_MOST)


def test_memory_is_bounded():
    g, rng = Guard(), random.Random(4)
    # Endless new ones, each with a link twice: more mutes than are kept.
    for i in range(6000):
        who, t = rng.getrandbits(64), i * .01
        for s in "example.com", chatter(rng), "example.net":
            g.judge(who, "Bot", s, t)
        assert _bounded(g)
    # One with strikes is not pushed out by those without any.
    h = Guard()
    h.judge(1, "Bot", "example.com", 0)
    for i in range(2, 3000):
        h.judge(i, "Ann", "hi", i * .01)
    assert h.strikes(1, 30) == 2
    # A mute lasts, whoever comes after.
    h.judge(1, "Bot", "example.net", 30)
    for i in range(3000, 6000):
        h.judge(i, "Ann", "hi", i * .01)
    assert h.muted(1, 60)


BITS = "a.b/:@-_ [](){}dotcom。www1l0е о😂🇩🇪\u200d\ufe0f\u0301한글ｆﾞ漢ا.$|,\\'\""
# Written to take long.
SLOW = (
        ".", "a.", "discord gg ", "t me ", "a b ", "((", "[dot] ", "free ", "1.1.1.1:", "www. ", "http ", "steam ", "://",
        "点", ". ", "i am steam ", "@a.", "-a", "0 1 ", "🆓", "🔥a.", "🇪🇽", "dot ", "d.o.t ", "discord code ", "tg ", "xn--")


def test_anything_goes_in():
    """And is done in a moment: the helper does everything else in the same loop."""
    rng, g, ms = random.Random(6), Guard(), []

    def one(s):
        # The best of three: another program may have had the processor.
        ms.append(min(took(lambda: Guard().judge(1, s, s, 0)) for _ in range(3)))
        g.judge(rng.randrange(300), s[:40], s, len(ms) * .3)
    one("")
    for i in range(3000):
        n = rng.randrange(161)
        s = ("".join(rng.choices(BITS, k=n)) if i % 2 else
             "".join(chr(rng.randrange(0x3000 if rng.random() < .5 else 0x1FFFF)) for _ in range(n)))
        one("".join("x" if "\ud800" <= c <= "\udfff" else c for c in s))
    for unit in SLOW:
        one(unit * (160 // len(unit)))
    one("a" * 100000)
    assert sum(ms) / len(ms) < 2 and max(ms) < 20


def test_time_with_full_tables():
    """The dearest case for waves and repeats: everything known is almost the same."""
    g, rng, t = Guard(), random.Random(8), 0
    base = [chr(97 + i * 7 % 26) for i in range(150)]

    def mixed():
        rng.shuffle(base)
        return "".join(base)
    ms = []
    for i in range(800):
        t += .1
        s = mixed()
        ms.append(took(lambda: g.judge(1000 + i % 400 % 350, "Ann", s, t)))
    ms = sorted(ms[400:])
    assert ms[200] < 2 and ms[380] < 5


# Found by people who tried to get around it --------------------------------------------

def test_read_to_its_end():
    """Pictures that read as a whole word do not push the rest out of sight."""
    for fill in ("🆓", "🆒", "﷽", "ﾞ", "．", "a "):
        assert guard.link(fill * 67 + " example.com/ab"), fill
        assert scam(fill * 67 + " steam gift cards, whatsapp me"), fill


def test_what_is_shown_is_judged():
    """Calmed, a text may say more than it did: what is shown is what counts."""
    fg = "🔥🎁"
    for s in (fg * 3 + "example" + fg * 5 + ".com/ab", fg * 3 + "www" + fg * 5 + ".example.com", "example.🔥com/ab",
              "example🔥.🎁com", "exam🔥ple.com", fg * 3 + "discord.g" + fg * 5 + "g/abcd"):
        assert Guard().judge(1, "Bot", s, 0).why == LINK, s
        assert Guard().own(s, 0).why == LINK, s
    g = Guard()
    assert g.judge(1, "Bot", fg * 3 + "vote for my t" + fg * 5 + "eam", 0).show == FOLDED
    for s in ("that was great.🔥 so good", "gg.🎉 live now", "hello.🇩🇪 here"):
        assert g.judge(2, "Ann", s, 0).show == SHOW, s


def test_nobody_is_muted_for_a_primed_sentence():
    """Two bots that say a common sentence over and over must not get the third
    one muted who means it."""
    g, said, hidden = Guard(), "where can i find the blacksmith", 0
    for i in range(60):
        t = i * 20
        g.judge(1, "Bot", said, t)
        g.judge(2, "Bot", said, t + 1)
        if i % 12 == 5:
            v = g.judge(10 + i, "Ann", said, t + 10)            # somebody else each time
            hidden += v.show == HIDE
            assert g.strikes(10 + i, t + 10) == 0 and not v.muted
    assert hidden <= 3
    # He says it, two bots after him, and he again: a repeat and no more.
    h = Guard()
    assert h.judge(5, "Ann", said, 0).show == SHOW
    h.judge(1, "Bot", said, 1)
    assert h.judge(2, "Bot", said, 2).why == WAVE
    assert h.judge(5, "Ann", said, 30).why == REPEAT and h.strikes(5, 30) == 0
    # Who goes on with it is a bot.
    k = Guard()
    for i in range(3):
        k.judge(1 + i, "Bot", said, i)
    assert any(k.judge(3, "Bot", said, 12 + i * 11).muted for i in range(4))


def test_ordinary_sentences_are_no_wave():
    for s in (
            "is the server down", "is the server down?", "did the game just crash", "can anyone hear me",
            "does this chat work", "is this thing working?", "where is everyone from", "i am from germany",
            "first time here, hello", "bonne nuit tout le monde", "всем доброй ночи", "좋은 아침입니다", "좋은 아침이에요",
            "おはようございます皆さん", "servidor caído?", "ist der server down", "sunucu çöktü mü", "le serveur est mort ?",
            "czy serwer padł", "il server è giù?", "o servidor caiu", "伺服器掛了嗎", "服务器挂了吗", "السيرفر طافي"):
        g = Guard()
        for who in range(1, 6):
            assert g.judge(who, "Ann", s, who * 4).show == SHOW, (s, who)
    # A longer text is none of that, and many with a short one are bots too.
    g = Guard()
    assert sum(g.judge(who, "Bot", "join guild dragons", who * .5).show == SHOW for who in range(1, 41)) <= 5
    # One who asks it all the time is still told once.
    assert g.judge(90, "Ann", "is the server down", 50).show == SHOW
    for t in 51, 52:
        assert g.judge(90, "Ann", "is the server down", t).why == REPEAT


def test_a_missing_blank_is_no_link():
    no_links(
        "that was crazy.lol", "wait.lol what", "hahaha.lol", "tamam.biz geldik", "bitti.biz", "need more.info please",
        "stun.cc is strong", "das war gut.net so schlecht", "claro.si", "grazie.si", "dobra.si", "andiamo.la",
        "well played.top", "good fight.live", "is it better.online or not", "watching it.tv is on", "he is important.vip",
        "yes sure.ok.lol", "bien.de nada", "vamos.es", "fertig.de", "merci.ca marche", "dobra.pl", "gracias.de nada",
        "done.club is next", "sure.he/she knows", "ok.and/or", "yes.day/night cycle", "config.json/settings",
        "see readme.md", "sitting at the dot", "the red dot online", "poison dot site", "bom dia,com certeza",
        "come on,net result", "my dot link is gone")
    # With more that looks like an address they are.
    links(
        "example.lol/ab", "my-example.biz", "example24.info", "www.example.cc", "sub.example.vip", "example(.)lol",
        "example.tv/live", "examplestore.biz")


def test_endings_nobody_listed():
    links(
        "example.promo/ab", "example.codes/ab", "example.deals/x", "example.sale/ab", "example.fyi/ab", "example.studio/ab",
        "example.cl/ab", "example.pk/ab", "example.agency/ab", "example.ke/ab", "example.exchange/ab",
        "xn--example-abc.xn--p1ai", "xn--example.com", "example.xn--p1ai/ab", "example.link/ab")


def test_more_disguises_of_a_link():
    for dot in ("﹒", "︒", "◦", "○", "˙", "⸳", "⚪", "⚬", "🔴", "🞄", "🄀"):
        links(f"example{dot}com/ab", f"go to example{dot}com")
    links(
        "🇪🇽🇦🇲🇵🇱🇪.🇨🇴🇲", "🇪🇽🇦🇲🇵🇱🇪.com/ab", "example.🇳🇪🇹", "ᗴ᙭ᗩᗰᑭᒪᗴ.ᑕOᗰ", "E᙭ᗩᗰᑭᒪE.ᑕOᗰ", "乇乂卂爪卩ㄥ乇.匚ㄖ爪", "𐌄𐌗𐌀𐌌𐌐𐌋𐌄.𐌂Ꝋ𐌌",
        "ꫀ᥊ꪖꪑρꪶꫀ.ᥴꪮꪑ", "єχαмρℓє.¢σм", "ɛxɐɱքʟɛ.ċօʍ", "example dot site", "example dot shop", "example dot info",
        "go to example dot online", "example dot site/ab", "example dot gg/ab", "example d.o.t com", "example d-o-t com",
        "example [d] com", "example (d) com", "example.c om", "example.co m", "example.c om/ab", "my example,com",
        "discord gg slash ab12", "discord . gg slash ab12", "discord invite code Ab12xY", "discord invite Ab12xY",
        "discord code: Ab12xY")
    no_links(
        "🇩🇪🇫🇷 hello", "🇩🇪.🇫🇷", "great.🇵🇱🇩🇪", "discord invite please", "discord code of conduct",
        "is there a discord invite anywhere", "好ㄚ.好ㄚ", "大家好○○", "1○2", "the 🔴 live event", "a.c om")


def test_names_that_advertise():
    for n in (
            "FREE SKINS tg exampleuser", "free nitro discord exampleuser", "Telegram exampleuser",
            "WhatsApp +1 202 555 0100", "cheap gold for sale 10$", "бесплатные скины", "Player 1234", "ρlayer 0001",
            "PLAYER 0007 "):
        assert guard.safe_name(76561190000005678, n) == "Player 5678", n
    for n in (
            "Ann", "Free Bird", "Freedom", "GoldSeller", "Keymaster", "Steam Support", "Player One", "Player 12",
            "Player12345", "Cashew", "Skinny", "Nitro", "Boost", "Crypto", "Discord Dan", "Tele", "Iron Trade", "山田太郎",
            "LINE"):
        assert guard.safe_name(76561190000005678, n) == n
    assert guard.safe_name(76561190000001234, "Player 1234") == "Player 1234"
    for n in "Yоu", "ＹＯＵ", "Y o u":
        assert guard.alike("You", n), n
    assert not guard.alike("You", "Youri") and not guard.alike("You", "")


def test_contact_bait():
    for s in (
            "add me on telegram exampleuser", "telegram: exampleuser cheap", "selling silver, telegram exampleuser",
            "whatsapp me for silver", "gold shop 100k = 5$ dc exampleuser", "add me on discord example_user99 cheap silver",
            "selling silver, dc exampleuser", "buy silver tg @example"):
        assert scam(s), s
    for s in (
            "is telegram down for you too", "my telegram crashed", "i dc every time i ride", "dc again",
            "add me on discord please", "i sell my silver ore in town", "how do i get more silver",
            "the discord server is nice", "selling my old sword for silver", "do you use whatsapp or telegram",
            "is there a telegram group", "i dc constantly since the patch", "where can i buy silver ore"):
        assert not scam(s), s
