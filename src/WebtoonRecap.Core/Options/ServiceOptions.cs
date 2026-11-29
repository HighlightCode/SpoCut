namespace WebtoonRecap.Core.Options;

public sealed class RagServiceOptions
{
    public const string Section = "RagService";
    /// <summary>Python AutoRAG 서비스 주소 (rag-service/app/main.py).</summary>
    public string BaseUrl { get; set; } = "http://localhost:8000";
    public int TimeoutSeconds { get; set; } = 180;
}

public sealed class RecapStorageOptions
{
    public const string Section = "RecapStorage";
    /// <summary>wwwroot 기준 상대 경로. rag-service 에서 받은 컷 이미지가 복사되고 /recaps/... 로 서빙됨.</summary>
    public string WebRelativeDir { get; set; } = "recaps";
    /// <summary>이미지 렌더 작업 최대 대기 시간. Codex CLI 는 컷당 1분 안팎 + 첫 실행 시 레퍼런스 생성.</summary>
    public int RenderTimeoutMinutes { get; set; } = 40;
}
