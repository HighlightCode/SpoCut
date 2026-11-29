using System.Net.Http.Json;
using System.Text.Json;
using WebtoonRecap.Core.Abstractions;
using WebtoonRecap.Core.Models;

namespace WebtoonRecap.Core.Services;

/// <summary>rag-service(FastAPI + AutoRAG) 호출용 typed HttpClient. JSON 은 snake_case.</summary>
public sealed class AutoRagClient(HttpClient http) : IRagClient
{
    private static readonly JsonSerializerOptions Json = new(JsonSerializerDefaults.Web)
    {
        PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower,
    };

    public async Task<IReadOnlyList<WorkInfo>> GetWorksAsync(CancellationToken ct = default)
        => await http.GetFromJsonAsync<List<WorkInfo>>("works", Json, ct) ?? [];

    public Task<RecapText> GetRecapAsync(RecapRequest request, CancellationToken ct = default)
        => PostAsync<RecapRequest, RecapText>("recap", request, ct);

    public Task<AskResult> AskAsync(AskRequest request, CancellationToken ct = default)
        => PostAsync<AskRequest, AskResult>("ask", request, ct);

    public Task<RenderJob> StartRenderAsync(RenderRequest request, CancellationToken ct = default)
        => PostAsync<RenderRequest, RenderJob>("images/render", request, ct);

    public async Task<RenderJob> GetRenderJobAsync(string jobId, CancellationToken ct = default)
        => (await http.GetFromJsonAsync<RenderJob>($"images/jobs/{Uri.EscapeDataString(jobId)}", Json, ct))!;

    public Task<GifJob> StartGifAsync(GifRequest request, CancellationToken ct = default)
        => PostAsync<GifRequest, GifJob>("images/gif", request, ct);

    public async Task<GifJob> GetGifJobAsync(string jobId, CancellationToken ct = default)
        => (await http.GetFromJsonAsync<GifJob>($"images/jobs/{Uri.EscapeDataString(jobId)}", Json, ct))!;

    public async Task<IReadOnlyList<GifHistoryItem>> GetGifHistoryAsync(CancellationToken ct = default)
        => await http.GetFromJsonAsync<List<GifHistoryItem>>("images/gifs", Json, ct) ?? [];

    public Task<byte[]> DownloadAsync(string relativeUrl, CancellationToken ct = default)
        => http.GetByteArrayAsync(relativeUrl.TrimStart('/'), ct);

    private async Task<TRes> PostAsync<TReq, TRes>(string path, TReq body, CancellationToken ct)
    {
        using var res = await http.PostAsJsonAsync(path, body, Json, ct);
        if (!res.IsSuccessStatusCode)
        {
            var detail = await res.Content.ReadAsStringAsync(ct);
            throw new InvalidOperationException($"rag-service /{path} 실패 ({(int)res.StatusCode}): {detail}");
        }
        return (await res.Content.ReadFromJsonAsync<TRes>(Json, ct))!;
    }
}
