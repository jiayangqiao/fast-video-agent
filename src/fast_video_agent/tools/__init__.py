"""The original twenty video tools, with transport-independent Python contracts."""

from .add_background_music import AddBackgroundMusicTool
from .add_image_to_video import AddImageToVideoTool
from .add_subtitles import AddSubtitlesTool
from .alter_video_rate import AlterVideoRateTool
from .concat_videos import ConcatVideosTool
from .gen_big_character_poster import GenBigCharacterPosterTool
from .gen_scripts_async import GenScriptsAsyncTool
from .gen_subtitles import GenSubtitlesTool
from .gen_title_sticker import GenTitleStickerTool
from .gen_tts_cosyvoice import GenTtsCosyvoiceTool
from .image_2_image import Image2ImageTool
from .image_frames_2_video import ImageFrames2VideoTool
from .modify_script_async import ModifyScriptAsyncTool
from .select_background_music_async import SelectBackgroundMusicAsyncTool
from .select_digital_human import SelectDigitalHumanTool
from .select_tts_async import SelectTtsAsyncTool
from .start_end_to_video import StartEndToVideoTool
from .sync_lips_plus import SyncLipsPlusTool
from .text_to_video_multi_scenes import TextToVideoMultiScenesTool
from .video_tts_speed_match import VideoTtsSpeedMatchTool

TOOL_CLASSES = (
    SelectDigitalHumanTool,
    SelectTtsAsyncTool,
    Image2ImageTool,
    GenBigCharacterPosterTool,
    AlterVideoRateTool,
    VideoTtsSpeedMatchTool,
    AddImageToVideoTool,
    ModifyScriptAsyncTool,
    StartEndToVideoTool,
    AddBackgroundMusicTool,
    SelectBackgroundMusicAsyncTool,
    GenSubtitlesTool,
    GenTitleStickerTool,
    GenScriptsAsyncTool,
    SyncLipsPlusTool,
    ConcatVideosTool,
    AddSubtitlesTool,
    TextToVideoMultiScenesTool,
    ImageFrames2VideoTool,
    GenTtsCosyvoiceTool,
)


def get_tools(*, tool_config=None, data_dir=None):
    return {tool.name: tool(tool_config=tool_config, data_dir=data_dir) for tool in TOOL_CLASSES}
