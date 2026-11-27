import os
import re
import hashlib
from typing import Optional
from PIL import Image

# Comprehensive semantic keyword map (Russian and English)
KEYWORD_EMOJI_MAP = [
    # Laughter / Humor
    (r"\b(смех|ржака|ржу|лол|хах|ахах|кек|funny|laugh|lol|rofl|lmao|haha|haha|joke)\b", "😂"),
    (r"\b(улыб|радост|счаст|хех|smile|happy|joy|glad|pleased)\b", "😊"),
    (r"\b(хихи|мило|cute|sweet|blush)\b", "🥰"),
    
    # Love / Romantic
    (r"\b(любл|любов|сердц|сердечк|лав|love|heart|adore|darling|honey)\b", "❤️"),
    (r"\b(поцелу|целу|kiss|muah)\b", "😘"),
    
    # Fire / Hype / Cool
    (r"\b(огонь|пожар|пламя|пушка|бомба|разрыв|топ|горяч|fire|flame|lit|hot|hype|bomb)\b", "🔥"),
    (r"\b(крут|босс|стил|очки|чилл|cool|boss|swag|style|chill|glasses)\b", "😎"),
    (r"\b(праздник|др|вечеринк|туса|пати|салют|поздравл|party|birthday|bday|celebrate|congrats)\b", "🎉"),
    (r"\b(маги|волшеб|сиян|звезд|magic|sparkle|star|shine)\b", "✨"),
    
    # Shock / Surprise
    (r"\b(шок|офиг|жест|вау|капец|кошмар|ужас|обалдет|wow|omg|shock|wtf|insane|crazy)\b", "😱"),
    (r"\b(глаза|смотр|глянь|look|eyes|see)\b", "👀"),
    
    # Sad / Cry
    (r"\b(груст|печал|слез|плач|рыда|обид|тоск|sad|cry|tears|sorrow|depress|pain)\b", "😢"),
    (r"\b(боль|устал|страдан|exhausted|tired|broken)\b", "💔"),
    
    # Anger / Evil
    (r"\b(зло|ярост|бесит|злюсь|гнев|черт|ненави|angry|rage|mad|hate|furious)\b", "😡"),
    (r"\b(дьявол|черт|демон|devil|evil)\b", "😈"),
    (r"\b(клоун|цирк|clown|circus)\b", "🤡"),
    (r"\b(череп|смерт|сдох|умер|dead|skull|rip|death)\b", "💀"),
    
    # Thinking / Doubt
    (r"\b(хм|дума|мысл|подозр|вопрос|сомнен|think|hmm|ponder|sus|question)\b", "🤔"),
    (r"\b(секрет|тихо|молч|shh|secret|quiet)\b", "🤫"),
    
    # Greetings / Hand gestures
    (r"\b(привет|здравствуй|хай|хелло|hi|hello|hey|greetings|welcome)\b", "👋"),
    (r"\b(пока|до свидания|прощай|bye|goodbye|farewell)\b", "👋"),
    (r"\b(лайк|класс|супер|одобр|гуд|да|like|thumbsup|good|great|nice|yes)\b", "👍"),
    (r"\b(дизлайк|фу|нет|dislike|bad|no)\b", "👎"),
    (r"\b(ок|хорошо|ладно|ok|okay|sure)\b", "👌"),
    (r"\b(побед|мир|victory|peace)\b", "✌️"),
    (r"\b(спасибо|молитв|спс|благодар|пожалуйст|плиз|thanks|thx|please|pray)\b", "🙏"),
    (r"\b(сила|мускул|кач|strong|power|biceps)\b", "💪"),
    
    # Animals
    (r"\b(кот|котик|кошк|киса|котен|cat|kitten|kitty|meow)\b", "🐱"),
    (r"\b(собак|пес|песик|щен|dog|puppy|woof)\b", "🐶"),
    (r"\b(медвед|мишк|bear)\b", "🐻"),
    (r"\b(лис|лисич|лиса|fox)\b", "🦊"),
    (r"\b(волк|wolf)\b", "🐺"),
    (r"\b(обезьян|мартыш|monkey|ape)\b", "🐵"),
    (r"\b(лягуш|жаб|пепе|frog|toad|pepe)\b", "🐸"),
    (r"\b(птиц|bird)\b", "🐦"),
    (r"\b(панд|panda)\b", "🐼"),
    (r"\b(зайч|кролик|bunny|rabbit)\b", "🐰"),
    
    # Money / Wealth
    (r"\b(деньг|бабк|кэш|бакс|доллар|богат|зарплат|валют|money|cash|rich|dollar|crypto)\b", "💰"),
    
    # Food / Drinks
    (r"\b(кофе|чай|кружк|coffee|tea)\b", "☕"),
    (r"\b(пиво|пивко|бар|бухл|beer|ale)\b", "🍺"),
    (r"\b(вин|бокал|wine)\b", "🍷"),
    (r"\b(пицц|pizza)\b", "🍕"),
    (r"\b(бургер|бург|burger)\b", "🍔"),
    (r"\b(торт|сладк|пирож|cake|dessert)\b", "🎂"),
    
    # Sleep / Night / Day
    (r"\b(спать|сон|уснул|ноч|споки|sleep|tired|night|zzz)\b", "😴"),
    (r"\b(солнц|утро|жар|sun|morning|sunny)\b", "☀️"),
    (r"\b(лун|вечер|moon)\b", "🌙"),
]

FALLBACK_EMOJIS = ["✨", "😊", "🔥", "👍", "😎", "🌟", "🐱", "🎉", "👌", "💫"]


def detect_emoji_from_text(text: str) -> Optional[str]:
    """Scans text for semantic keywords and returns the most relevant emoji."""
    if not text:
        return None
        
    # Normalize filename separators (_, -, .) to spaces so \b matches cleanly
    lowered = re.sub(r"[_\-.]+", " ", text.lower())
    for pattern, emoji in KEYWORD_EMOJI_MAP:
        if re.search(pattern, lowered, re.IGNORECASE):
            return emoji
    return None


def analyze_image_color_tone(image_path: str) -> Optional[str]:
    """
    Analyzes dominant color hue and brightness of an image to suggest an emoji.
    """
    if not image_path or not os.path.exists(image_path):
        return None
        
    try:
        with Image.open(image_path) as img:
            # Resize small for fast calculation
            small = img.convert("RGBA").resize((32, 32))
            
            # Extract non-transparent pixels
            pixels = [p for p in small.getdata() if p[3] > 64]
            if not pixels:
                return None
                
            total_r = sum(p[0] for p in pixels)
            total_g = sum(p[1] for p in pixels)
            total_b = sum(p[2] for p in pixels)
            count = len(pixels)
            
            avg_r = total_r / count
            avg_g = total_g / count
            avg_b = total_b / count
            
            brightness = (0.299 * avg_r + 0.587 * avg_g + 0.114 * avg_b)
            
            # Dark / Night tones
            if brightness < 45:
                return "🖤"
            # Very bright / light
            if brightness > 220:
                return "✨"
                
            # Distinct color dominance
            if avg_r > 150 and avg_g < 100 and avg_b < 100:
                # Strong Red
                return "❤️"
            if avg_r > 180 and avg_g > 100 and avg_b < 70:
                # Orange / Fire
                return "🔥"
            if avg_r > 180 and avg_g > 180 and avg_b < 100:
                # Yellow / Sunny
                return "☀️"
            if avg_g > avg_r + 35 and avg_g > avg_b + 35:
                # Nature / Green
                return "🌿"
            if avg_b > avg_r + 35 and avg_b > avg_g + 20:
                # Water / Sky / Blue
                return "🌊"
            if avg_r > 160 and avg_b > 160 and avg_g < 130:
                # Purple / Magenta
                return "💜"
    except Exception:
        pass
        
    return None


def detect_relevant_emoji(
    image_path: Optional[str] = None,
    caption: str = "",
    filename: str = "",
    default_fallback: Optional[str] = None
) -> str:
    """
    Multimodal smart emoji detection:
    1. Lexical analysis of caption.
    2. Lexical analysis of filename.
    3. Computer vision color/tone heuristic on image.
    4. Deterministic fallback pool.
    """
    # 1. Caption keyword detection
    if caption:
        emoji = detect_emoji_from_text(caption)
        if emoji:
            return emoji
            
    # 2. Filename keyword detection
    if filename:
        emoji = detect_emoji_from_text(filename)
        if emoji:
            return emoji
            
    # 3. Image visual analysis
    if image_path:
        color_emoji = analyze_image_color_tone(image_path)
        if color_emoji:
            return color_emoji
            
    # 4. Fallback
    if default_fallback and default_fallback != "⭐":
        return default_fallback
        
    # Rotate based on hash for variety rather than boring static star
    seed = (caption or filename or (os.path.basename(image_path) if image_path else ""))
    if seed:
        idx = int(hashlib.md5(seed.encode()).hexdigest(), 16) % len(FALLBACK_EMOJIS)
        return FALLBACK_EMOJIS[idx]
        
    return "✨"
