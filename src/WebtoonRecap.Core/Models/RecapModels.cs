using System.Text.Json.Serialization;

namespace WebtoonRecap.Core.Models;

/// <summary>작품(웹툰/웹소설) 메타 정보. rag-service 의 /works 응답과 1:1.</summary>
public sealed record WorkInfo(string WorkId, string Title, string Kind, int EpisodeCount);

/// <summary>"N화까지 읽었다" 기준의 요약 요청.</summary>
/// <param name="GenerateImages">true 면 rag-service 렌더 작업(Codex CLI 등)으로 장면 컷을 만든다. rag-service /recap 으로는 전송 안 함.</param>
public sealed record RecapRequest(
    string WorkId,
    int UpToEpisode,
    int MaxScenes = 6,
    [property: JsonIgnore] bool GenerateImages = false);

/// <summary>요약 이미지 한 컷을 만들기 위한 장면 정보 (LLM이 구조화해서 돌려줌).</summary>
public sealed record SceneCard(
    int Order,
    int FromEpisode,
    int ToEpisode,
    string Caption,                          // 화면에 보여줄 한 줄 설명 (한국어)
    string ImagePrompt,                      // 이미지 프롬프트
    IReadOnlyList<string>? Characters = null, // 장면에 등장하는 인물 → 레퍼런스 선택에 사용
    string? Location = null);

/// <summary>rag-service 의 /recap 결과.</summary>
public sealed record RecapText(
    string WorkId,
    int UpToEpisode,
    string Summary,
    IReadOnlyList<string> Characters,
    IReadOnlyList<SceneCard> Scenes,
    string Mode = "openai");   // "openai" | "mock"

/// <summary>렌더된 컷 하나 + 실제로 첨부된 레퍼런스 이름.</summary>
public sealed record RenderedScene(
    int Order,
    int FromEpisode,
    int ToEpisode,
    string Caption,
    string Panel,
    string PanelUrl,
    IReadOnlyList<string> References);

/// <summary>rag-service /images/render 결과.</summary>
public sealed record RenderResult(
    string WorkId,
    int UpToEpisode,
    string Backend,
    string Dir,
    string Stitched,
    string StitchedUrl,
    IReadOnlyList<RenderedScene> Scenes);

/// <summary>작업 진행도: 0~100 %, 지금 하는 단계 이름.</summary>
public sealed record JobProgress(int Pct, string? Label = null);

public sealed record RenderJob(
    string JobId,
    string Status,                 // queued | running | done | failed
    string Backend,
    IReadOnlyList<string>? Log,
    RenderResult? Result,
    string? Error,
    JobProgress? Progress = null);

public sealed record RenderRequest(string WorkId, int UpToEpisode, int MaxScenes, string? Backend = null, bool Force = false);

/// <summary>최종 결과: 텍스트 요약 + (선택) 이어붙인 한 장짜리 이미지.</summary>
public sealed record RecapResult(
    RecapText Text,
    string? StitchedImageUrl,
    IReadOnlyList<RenderedScene> RenderedScenes,
    string? ImageBackend = null);

// ---------------- 다시보기 GIF ----------------

/// <summary>직전 Recent 화(UpToEpisode-Recent+1 ~ UpToEpisode) 다시보기 GIF 요청.</summary>
public sealed record GifRequest(string WorkId, int UpToEpisode, int Recent = 3,
    string? Backend = null, string? Llm = null, bool Force = false, int? FromEpisode = null, int? DurationSeconds = null, int? CutsPerEpisode = null,
    bool? Grid = null, bool? RichDialogue = null);

/// <param name="Adapted">true 면 원문에 없는 각색 대사 (원문 대사가 없는 회차에 회차 내용만으로 만든 한 줄).</param>
public sealed record GifDialogue(string Speaker, string Line, bool Adapted = false);

/// <summary>GIF 구간별 재생 시간 (읽기 속도 기반).</summary>
public sealed record GifTimelinePart(string Part, int Ms);

public sealed record GifBeat(int Episode, string Narration, IReadOnlyList<GifDialogue>? Dialogues,
    IReadOnlyList<string>? Characters, string? Location, int Cut = 1);

public sealed record GifStoryboard(string WorkId, string Title, int FromEpisode, int ToEpisode, string Mode,
    IReadOnlyList<GifBeat> Beats, IReadOnlyList<string>? OpenThreads, int CutsPerEpisode = 1);

public sealed record GifPanel(int Episode, IReadOnlyList<string> References, int Cut = 1);

public sealed record GifResult(string Gif, string GifUrl, string Backend, string Llm,
    GifStoryboard Storyboard, IReadOnlyList<GifPanel> Panels,
    IReadOnlyList<GifTimelinePart>? Timeline = null, int TotalMs = 0, double ReadCps = 0);

public sealed record GifJob(string JobId, string Status, string Backend, IReadOnlyList<string>? Log,
    GifResult? Result, string? Error, JobProgress? Progress = null);

/// <summary>rag-service 가 보관 중인 이전 GIF 한 건 (목록용).</summary>
public sealed record GifHistoryItem(string WorkId, string Title, string CreatedAt, GifResult Result);

/// <summary>이전 GIF + 웹 서버 wwwroot 로 복사된 주소.</summary>
public sealed record RecapGifEntry(string WorkId, string Title, string CreatedAt, RecapGif Gif);

/// <summary>웹 서버 wwwroot 로 복사된 GIF 주소 + 콘티.</summary>
public sealed record RecapGif(GifResult Result, string LocalUrl);

public sealed record AskRequest(string WorkId, int UpToEpisode, string Question);

public sealed record AskResult(string Answer, IReadOnlyList<SourcePassage> Sources);

public sealed record SourcePassage(string DocId, int Episode, string Snippet);
