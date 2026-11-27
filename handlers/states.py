from aiogram.fsm.state import State, StatesGroup

class PackStates(StatesGroup):
    waiting_for_pack_title = State()
    waiting_for_first_media = State()
    waiting_for_new_title = State()
    waiting_for_import_pack = State()
    waiting_for_clone_pack = State()

class SettingsStates(StatesGroup):
    waiting_for_emoji = State()

class StickerEditStates(StatesGroup):
    waiting_for_new_emoji = State()

class ConverterStates(StatesGroup):
    waiting_for_media = State()

class EmoteBuilderStates(StatesGroup):
    active = State()
