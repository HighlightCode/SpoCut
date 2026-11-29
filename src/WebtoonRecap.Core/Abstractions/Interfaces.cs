using WebtoonRecap.Core.Models;

namespace WebtoonRecap.Core.Abstractions;

/// <summary>AutoRAG 기반 Python 서비스와의 통신 (요약·질문·레퍼런스 기반 이미지 렌더링).</summary>
public interface IRagClient
{
    Task<IReadOnlyList<WorkInfo>> GetWorksAsync(CancellationToken ct = default);
    Task<RecapText> GetRecapAsync(RecapRequest request, CancellationToken ct = default);
    Task<AskResult> AskAsync(AskRequest request, CancellationToken ct = default);

    /// <summary>이미지 렌더 작업 시작 (Codex CLI / OpenAI / mock 은 rag-service 가 결정).</summary>
    Task<RenderJob> StartRenderAsync(RenderRequest request, CancellationToken ct = default);
    Task<RenderJob> GetRenderJobAsync(string jobId, CancellationToken ct = default);
    /// <summary>직전 N화 다시보기 GIF 작업 시작 / 조회.</summary>
    Task<GifJob> StartGifAsync(GifRequest request, CancellationToken ct = default);
    Task<GifJob> GetGifJobAsync(string jobId, CancellationToken ct = default);
    /// <summary>이미 만들어 둔 다시보기 GIF 목록 (최신순).</summary>
    Task<IReadOnlyList<GifHistoryItem>> GetGifHistoryAsync(CancellationToken ct = default);
    /// <summary>rag-service 가 서빙하는 파일(/files/...) 다운로드.</summary>
    Task<byte[]> DownloadAsync(string relativeUrl, CancellationToken ct = default);
}

/// <summary>요약 → (선택) 레퍼런스 기반 컷 렌더링 전체 오케스트레이션.</summary>
public interface IRecapPipeline
{
    Task<RecapResult> RunAsync(RecapRequest request, IProgress<string>? progress = null, CancellationToken ct = default,
        IProgress<JobProgress>? percent = null);
    /// <summary>직전 N화 다시보기 GIF 생성 (콘티 → 레퍼런스 첨부 컷 → 말풍선·자막 합성).</summary>
    Task<RecapGif> RunGifAsync(GifRequest request, IProgress<string>? progress = null, CancellationToken ct = default,
        IProgress<JobProgress>? percent = null);
    /// <summary>이전에 만든 GIF 목록 (필요하면 웹 서버로 복사해 바로 볼 수 있게 한다).</summary>
    Task<IReadOnlyList<RecapGifEntry>> GetGifHistoryAsync(CancellationToken ct = default);
}
