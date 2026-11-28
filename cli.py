import argparse
import sys
import logging
from app.engine.pipeline import VideoEnginePipeline

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)]
)

def main():
    parser = argparse.ArgumentParser(description="YouTube to Viral Shorts Video Engine")
    parser.add_argument("--url", type=str, required=True, help="YouTube video URL")
    parser.add_argument("--shorts", type=int, default=None, help="Number of viral shorts to generate (default: 3, or 1 when --prompt is given)")
    parser.add_argument("--prompt", type=str, default=None, help="Custom prompt to guide scene selection and editing (e.g. 'Find the police chase, 1.15x speed, vibrant')")
    parser.add_argument("--mode", type=str, default="auto_split_facecam", choices=["auto_split_facecam", "podcast_split", "facecam_top_left", "facecam_top_right", "facecam_bottom_left", "facecam_bottom_right", "blur_background", "crop_center"], help="Framing mode")
    parser.add_argument("--gemini-key", type=str, default=None, help="Google Gemini API key for AI viral detection, titles, descriptions & tags")
    parser.add_argument("--captions", dest="burn_captions", action="store_true", default=True, help="Burn dynamic animated captions (default: True)")
    parser.add_argument("--no-captions", dest="burn_captions", action="store_false", help="Disable subtitles / export clean video without captions")
    parser.add_argument("--caption-position", type=str, default="near_facecam", choices=["near_facecam", "middle", "bottom"], help="Caption position relative to video and facecam")
    parser.add_argument("--series", action="store_true", help="Enable episodic Series Mode (Part 1, Part 2, ... with story ordering & badge)")
    parser.add_argument("--series-title", type=str, default=None, help="Custom title for the series (e.g. 'GTA 6 Walkthrough')")
    parser.add_argument("--full-video-series", action="store_true", help="Partition entire video from 0:00 to end into continuous episodic Series (Part 1 to End)")
    parser.add_argument("--all-clips", action="store_true", help="Generate all possible non-overlapping viral moments across the video")
    parser.add_argument("--quality", type=str, default="1080p", choices=["best", "1080p", "720p", "4k"], help="Download video quality (default: 1080p)")
    parser.add_argument("--live-duration", type=int, default=300, help="Chunk size in seconds for active YouTube Live streams (default: 300 = 5m)")
    parser.add_argument("--no-live-continuous", dest="live_continuous", action="store_false", default=True, help="Capture only 1 live chunk instead of continuous chunking until stream ends")
    parser.add_argument("--no-live-chat", dest="use_live_chat", action="store_false", default=True, help="Disable reading YouTube Live Chat replay for viral spike detection")
    parser.add_argument("--thumbnail-style", type=str, default="auto", choices=["auto", "gaming_hype", "podcast_clean", "reaction_shock", "cinematic_drama"], help="Thumbnail trend & audience style (default: auto)")
    parser.add_argument("--keep-source", action="store_true", help="Keep downloaded source video on disk (default: delete to save storage)")
    parser.add_argument("--whisper-model", type=str, default="base", choices=["tiny", "base", "small", "medium"], help="Whisper model size")
    parser.add_argument("--downloads", type=str, default="downloads", help="Downloads directory")
    parser.add_argument("--outputs", type=str, default="outputs", help="Outputs directory")

    args = parser.parse_args()

    if args.all_clips:
        num_shorts = -1
    elif args.shorts is not None:
        num_shorts = args.shorts
    elif args.prompt:
        num_shorts = 1
    else:
        num_shorts = 3
    is_series = args.series or args.full_video_series

    print("\n" + "="*60)
    print("🎬  VIRAL SHORTS VIDEO ENGINE (DOCKER / CLI)  🎬")
    print(f"🔗 Target URL: {args.url}")
    print(f"⚡ Mode: {args.mode}")
    print(f"✂️  Shorts: {'All Possible Clips' if num_shorts == -1 else f'{num_shorts} Clips'}")
    print(f"🎞️ Download Quality: {args.quality}")
    print(f"📺 Series Mode: {'Full Video Continuous Series' if args.full_video_series else ('Top Viral Series' if is_series else 'Disabled')}")
    print(f"📍 Caption Position: {args.caption_position}")
    print(f"📝 Animated Captions: {'Enabled' if args.burn_captions else 'Disabled (Clean Video)'}")
    print(f"🧹 Auto Cleanup Source: {'Disabled (Keep Video)' if args.keep_source else 'Enabled (Auto Delete Video)'}")
    print("="*60 + "\n")

    pipeline = VideoEnginePipeline(
        downloads_dir=args.downloads,
        outputs_dir=args.outputs,
        whisper_model=args.whisper_model
    )

    try:
        results = pipeline.process_youtube_video(
            url=args.url,
            num_shorts=num_shorts,
            framing_mode=args.mode,
            burn_captions=args.burn_captions,
            video_quality=args.quality,
            series_mode=is_series,
            series_title=args.series_title,
            caption_position=args.caption_position,
            delete_source=not args.keep_source,
            gemini_api_key=args.gemini_key,
            full_video_series=args.full_video_series,
            custom_prompt=args.prompt,
            live_capture_seconds=args.live_duration,
            live_continuous=args.live_continuous,
            use_live_chat=args.use_live_chat,
            thumbnail_style=args.thumbnail_style
        )

        print("\n" + "="*60)
        print("🎉 PIPELINE COMPLETED SUCCESSFULLY!")
        print(f"📺 Source Video: {results['title']}")
        print(f"📂 Total Shorts Generated: {len(results['shorts'])}")
        print("="*60)
        for s in results["shorts"]:
            print(f"\n▶ Short #{s['short_id']}: {s['title']}")
            print(f"   ⏱  Duration: {s['duration']}s ({s['start']}s -> {s['end']}s)")
            print(f"   🔥 Virality Score: {s['score']}/100")
            print(f"   💡 Reason: {s['reason']}")
            print(f"   📁 File: {s['file_path']}")
        print("\n" + "="*60 + "\n")

    except Exception as e:
        print(f"\n❌ Error processing video: {str(e)}", file=sys.stderr)
        sys.exit(1)

if __name__ == "__main__":
    main()
