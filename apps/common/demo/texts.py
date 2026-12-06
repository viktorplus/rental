"""Demo texts in Russian, the language landlords write in: listings, reviews, searches, reasons of cancellations.

The listings come in English and German too (TRANSLATED), as translated texts of the same listings.
"""

from apps.common.choices import Language
from apps.listings.choices import HousingType

# The title of a listing: {rooms} rooms, {place} - its district or city.
TITLES = {
    HousingType.APARTMENT: "{rooms}-комнатная квартира, {place}",
    HousingType.HOUSE: "{rooms}-комнатный дом, {place}",
    HousingType.STUDIO: "Студия, {place}",
    HousingType.ROOM: "Комната в квартире, {place}",
}
DESCRIPTIONS = {
    HousingType.APARTMENT: [
        "Светлая квартира в доме с лифтом. Окна выходят в тихий двор, поэтому ночью ничего не мешает спать. На кухне "
        "есть плита, духовка, посудомоечная машина и вся посуда. До остановки трамвая пять минут пешком, рядом "
        "супермаркет и пекарня.",
        "Квартира с балконом и видом на крыши старого города. Высокие потолки, деревянный пол, удобные кровати. Wi-Fi "
        "быстрый, есть рабочий стол. Постельное бельё и полотенца входят в цену.",
        "Уютная квартира после ремонта. Подойдёт семье с детьми: есть детская кроватка и стульчик, во дворе площадка. "
        "Стиральная машина в ванной. Парковка во дворе бесплатная.",
        "Просторная квартира недалеко от вокзала. Удобно, если вы приехали на поезде или в командировку. Заселение в "
        "любое время: ключи лежат в сейфе у двери. Курить можно только на балконе.",
    ],
    HousingType.HOUSE: [
        "Дом с садом и террасой для большой компании. В саду есть гриль и стол под навесом. Две ванные, большая кухня, "
        "камин в гостиной. Парковка на два автомобиля у входа.",
        "Тихий дом на спокойной улице. Утром слышно только птиц, а до центра двадцать минут на автобусе. Можно "
        "приехать с собакой: сад огорожен. Дрова для камина лежат в сарае.",
        "Семейный дом, где есть место всем: отдельные спальни, игровая комната и сад с качелями. Кухня полностью "
        "оборудована, рядом детская площадка и продуктовый магазин.",
    ],
    HousingType.STUDIO: [
        "Компактная студия для одного человека или пары. Удобная кровать, маленькая кухня, душ и быстрый Wi-Fi. "
        "Магазины и кафе в соседнем доме, метро в трёх минутах ходьбы.",
        "Новая студия на верхнем этаже с большим окном. Есть кондиционер, кофемашина и рабочий стол. Дом тихий, "
        "вечеринки запрещены.",
        "Студия с отдельным входом из двора. Всё под рукой: кухня, стиральная машина, место для велосипеда. "
        "Заселение после 15:00, раньше по договорённости.",
    ],
    HousingType.ROOM: [
        "Комната в квартире, где живём мы с мужем и кошка. Кухня и ванная общие, на двери комнаты есть замок. Утром "
        "угощаем кофе и подсказываем, куда сходить.",
        "Светлая комната с письменным столом, хорошо подойдёт студенту или на время практики. До университета десять "
        "минут на велосипеде. Wi-Fi и стирка входят в цену.",
        "Спокойная комната с видом в сад. В квартире ещё две комнаты, соседи работают и рано ложатся спать. "
        "Кухней можно пользоваться в любое время.",
    ],
}
# The demo listings in English and German, item by item in the order of TITLES and DESCRIPTIONS: seed writes them as
# machine translations, so the model is not asked to translate a demo listing.
TITLES_EN = {
    HousingType.APARTMENT: "{rooms}-room apartment, {place}",
    HousingType.HOUSE: "{rooms}-room house, {place}",
    HousingType.STUDIO: "Studio, {place}",
    HousingType.ROOM: "Room in an apartment, {place}",
}
TITLES_DE = {
    HousingType.APARTMENT: "{rooms}-Zimmer-Wohnung, {place}",
    HousingType.HOUSE: "{rooms}-Zimmer-Haus, {place}",
    HousingType.STUDIO: "Studioapartment, {place}",
    HousingType.ROOM: "Zimmer in einer Wohnung, {place}",
}
DESCRIPTIONS_EN = {
    HousingType.APARTMENT: [
        "Bright apartment in a building with a lift. The windows face a quiet courtyard, so nothing disturbs your "
        "sleep at night. The kitchen has a stove, an oven, a dishwasher and all the dishes. The tram stop is a "
        "five-minute walk away, with a supermarket and a bakery nearby.",
        "Apartment with a balcony and a view over the roofs of the old town. High ceilings, wooden floors, comfortable "
        "beds. Fast Wi-Fi and a desk. Bed linen and towels are included in the price.",
        "Cosy, newly renovated apartment. It suits a family with children: there is a cot and a high chair, and a "
        "playground in the courtyard. Washing machine in the bathroom. Parking in the courtyard is free.",
        "Spacious apartment close to the railway station. Handy if you arrive by train or on a business trip. Check-in "
        "at any time: the keys are in a key safe by the door. Smoking is allowed on the balcony only.",
    ],
    HousingType.HOUSE: [
        "House with a garden and a terrace for a large group. The garden has a barbecue and a table under a canopy. "
        "Two bathrooms, a large kitchen, a fireplace in the living room. Parking for two cars at the entrance.",
        "Quiet house on a calm street. In the morning you hear only the birds, and the centre is twenty minutes away "
        "by bus. You are welcome to bring your dog: the garden is fenced. Firewood for the fireplace is in the shed.",
        "Family house with room for everyone: separate bedrooms, a playroom and a garden with a swing. The kitchen is "
        "fully equipped; a playground and a grocery shop are nearby.",
    ],
    HousingType.STUDIO: [
        "Compact studio for one person or a couple. Comfortable bed, small kitchen, shower and fast Wi-Fi. Shops and "
        "cafés next door, the underground is a three-minute walk away.",
        "New top-floor studio with a large window. Air conditioning, a coffee machine and a desk. The building is "
        "quiet; parties are not allowed.",
        "Studio with its own entrance from the courtyard. Everything at hand: kitchen, washing machine, space for a "
        "bicycle. Check-in after 15:00, earlier by arrangement.",
    ],
    HousingType.ROOM: [
        "A room in the apartment where my husband and I live with our cat. The kitchen and bathroom are shared, and "
        "the room door has a lock. In the morning we offer coffee and tips on where to go.",
        "Bright room with a desk, well suited to a student or for an internship. The university is ten minutes away by "
        "bike. Wi-Fi and laundry are included in the price.",
        "Quiet room overlooking the garden. There are two more rooms in the apartment; the flatmates work and go to "
        "bed early. You can use the kitchen at any time.",
    ],
}
DESCRIPTIONS_DE = {
    HousingType.APARTMENT: [
        "Helle Wohnung in einem Haus mit Aufzug. Die Fenster gehen auf einen ruhigen Innenhof, deshalb stört nachts "
        "nichts den Schlaf. In der Küche gibt es Herd, Backofen, Geschirrspüler und das komplette Geschirr. Bis zur "
        "Straßenbahnhaltestelle sind es fünf Minuten zu Fuß, in der Nähe gibt es einen Supermarkt und eine Bäckerei.",
        "Wohnung mit Balkon und Blick über die Dächer der Altstadt. Hohe Decken, Holzboden, bequeme Betten. Schnelles "
        "WLAN und ein Schreibtisch. Bettwäsche und Handtücher sind im Preis inbegriffen.",
        "Gemütliche, frisch renovierte Wohnung. Ideal für eine Familie mit Kindern: Es gibt ein Kinderbett und einen "
        "Hochstuhl, im Hof einen Spielplatz. Waschmaschine im Bad. Parken im Hof ist kostenlos.",
        "Geräumige Wohnung nahe dem Bahnhof. Praktisch, wenn Sie mit dem Zug oder auf Dienstreise anreisen. Check-in "
        "jederzeit: Die Schlüssel liegen in einem Schlüsseltresor an der Tür. Rauchen nur auf dem Balkon.",
    ],
    HousingType.HOUSE: [
        "Haus mit Garten und Terrasse für eine große Gruppe. Im Garten gibt es einen Grill und einen überdachten "
        "Tisch. Zwei Bäder, eine große Küche, ein Kamin im Wohnzimmer. Parkplätze für zwei Autos am Eingang.",
        "Ruhiges Haus in einer stillen Straße. Morgens hört man nur die Vögel, ins Zentrum sind es zwanzig Minuten mit "
        "dem Bus. Sie können mit Hund anreisen: Der Garten ist eingezäunt. Brennholz für den Kamin liegt im Schuppen.",
        "Familienhaus mit Platz für alle: getrennte Schlafzimmer, ein Spielzimmer und ein Garten mit Schaukel. Die "
        "Küche ist voll ausgestattet, in der Nähe gibt es einen Spielplatz und einen Lebensmittelladen.",
    ],
    HousingType.STUDIO: [
        "Kompaktes Studio für eine Person oder ein Paar. Bequemes Bett, kleine Küche, Dusche und schnelles WLAN. "
        "Geschäfte und Cafés im Nachbarhaus, die U-Bahn ist drei Gehminuten entfernt.",
        "Neues Studio im obersten Stock mit großem Fenster. Klimaanlage, Kaffeemaschine und Schreibtisch sind "
        "vorhanden. Das Haus ist ruhig, Partys sind verboten.",
        "Studio mit eigenem Eingang vom Hof. Alles griffbereit: Küche, Waschmaschine, Platz für ein Fahrrad. Check-in "
        "ab 15:00 Uhr, früher nach Absprache.",
    ],
    HousingType.ROOM: [
        "Ein Zimmer in der Wohnung, in der mein Mann und ich mit unserer Katze wohnen. Küche und Bad werden geteilt, "
        "die Zimmertür hat ein Schloss. Morgens gibt es Kaffee und Tipps, wohin man gehen kann.",
        "Helles Zimmer mit Schreibtisch, gut geeignet für Studierende oder für die Zeit eines Praktikums. Zur "
        "Universität sind es zehn Minuten mit dem Fahrrad. WLAN und Wäsche sind im Preis inbegriffen.",
        "Ruhiges Zimmer mit Blick in den Garten. In der Wohnung gibt es zwei weitere Zimmer, die Mitbewohner arbeiten "
        "und gehen früh schlafen. Die Küche kann jederzeit genutzt werden.",
    ],
}
# The one way to the translations: language -> {"titles": ..., "descriptions": ...}, a key for each language of
# TRANSLATION_LANGUAGES.
TRANSLATED = {
    Language.EN: {"titles": TITLES_EN, "descriptions": DESCRIPTIONS_EN},
    Language.DE: {"titles": TITLES_DE, "descriptions": DESCRIPTIONS_DE},
}
# Comments of a review by its rating; a review may also come without one.
REVIEWS = {
    5: ["Всё точно как на фото. Чисто, тихо, хозяева отвечают сразу. Обязательно приедем ещё.",
        "Прекрасное место! Удобные кровати, на кухне есть всё нужное, рядом магазины.",
        "Лучшее жильё за всю поездку. Встретили, всё показали, посоветовали хорошее кафе."],
    4: ["Хорошее место за свои деньги. Немного слышно соседей, в остальном всё отлично.",
        "Чисто и удобно, до центра близко. Не хватило только штор поплотнее.",
        "Нам понравилось. Wi-Fi иногда пропадал, но хозяева быстро помогли."],
    3: ["Нормально на пару ночей. Мебель старая, зато транспорт рядом.",
        "Расположение хорошее, но уборка могла быть лучше.",
        "Жить можно, но на фото всё выглядит новее."],
    2: ["Было холодно, отопление включили только на второй день.",
        "Шумная улица, с открытым окном не уснуть. В описании этого нет."],
    1: ["Ждали ключи больше часа, в ванной было грязно. Не советую.",
        "Не работала горячая вода, и до выезда её так и не починили."],
}
# Searches of demo users: words of the texts above, so each of them finds listings.
KEYWORDS = ["балкон", "сад", "тихий", "wi-fi", "парковка", "камин", "студия", "рабочий стол", "кухня", "комната",
            "с собакой", "метро"]
# Reasons given at a cancellation; the reason does not tell who cancelled: the booking history does.
CANCELLATION_REASONS = ["Протечка в ванной", "В квартире начался ремонт", "Даты забронировали дважды по ошибке",
                        "Сломалось отопление"]
