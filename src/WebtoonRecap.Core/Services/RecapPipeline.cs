using Microsoft.AspNetCore.Hosting;
using Microsoft.Extensions.Logging;
using Microsoft.Extensions.Options;
using WebtoonRecap.Core.Abstractions;
using WebtoonRecap.Core.Models;
using WebtoonRecap.Core.Options;

namespace WebtoonRecap.Core.Services;

/// <summary>
/// 1) rag-service 에서 "N화까지" 요약 + 장면 카드 받기 (스포일러 컷오프는 Python 쪽에서 보장)
/// 2) (선택) rag-service 렌더 작업 시작 → 장면마다 인물·장소 레퍼런스를 첨부해 Codex CLI 등으로 컷 생성
///    → 진행 로그를 폴링해 화면에 표시
/// 3) 결과 컷/이어붙인 이미지를 wwwroot/recaps/{work}/{N}/ 로 복사해 같은 출처에서 서빙
/// 이미지 생성 로직·레퍼런스 라이브러리는 rag-service 한 곳에만 있으므로 CLI 와 웹 결과가 동일하다.
/// </summary>
public sealed class RecapPipeline(
    IRagClient rag,
    IWebHostEnvironment env,
    IOptions<RecapStorageOptions> storage,
    ILogger<RecapPipeline> log) : IRecapPipeline
{
    private readonly RecapStorageOptions _storage = storage.Value;

    public async Task<RecapResult> RunAsync(RecapRequest request, IProgress<string>? progress = null, CancellationToken ct = default,
        IProgress<JobProgress>? percent = null)
    {
        progress?.Report($"{request.UpToEpisode}화까지의 내용을 AutoRAG로 정리하는 중...");
        if (request.GenerateImages) percent?.Report(new JobProgress(2, "줄거리 정리 중"));
        var text = await rag.GetRecapAsync(request, ct);
        text = text with { Scenes = text.Scenes.OrderBy(s => s.Order).ToList() };

        if (!request.GenerateImages)
            return new RecapResult(text, null, []);

        var job = await rag.StartRenderAsync(new RenderRequest(request.WorkId, request.UpToEpisode, request.MaxScenes), ct);
        progress?.Report($"이미지 생성 시작 ({job.Backend})");
        percent?.Report(new JobProgress(5, "이미지 생성 시작"));

        var deadline = DateTime.UtcNow + TimeSpan.FromMinutes(_storage.RenderTimeoutMinutes);
        var shown = 0;
        while (job.Status is "queued" or "running")
        {
            if (DateTime.UtcNow > deadline)
                throw new TimeoutException($"이미지 생성이 {_storage.RenderTimeoutMinutes}분 안에 끝나지 않았습니다 (job {job.JobId}).");
            await Task.Delay(TimeSpan.FromSeconds(2), ct);
            job = await rag.GetRenderJobAsync(job.JobId, ct);
            if (job.Progress is { } rp) percent?.Report(rp);
            var lines = job.Log ?? [];
            if (lines.Count > shown)
            {
                progress?.Report($"[{job.Backend}] {lines[^1]}");
                shown = lines.Count;
            }
        }

        if (job.Status != "done" || job.Result is null)
            throw new InvalidOperationException($"이미지 생성 실패: {job.Error}");

        // rag-service 파일을 웹 서버 wwwroot 로 복사 (브라우저가 rag-service 에 직접 접근하지 않도록)
        var r = job.Result;
        var relDir = Path.Combine(_storage.WebRelativeDir, Sanitize(r.WorkId), Sanitize(Path.GetFileName(r.Dir)));
        var absDir = Path.Combine(env.WebRootPath, relDir);
        Directory.CreateDirectory(absDir);

        async Task<string> Copy(string url, string name)
        {
            await File.WriteAllBytesAsync(Path.Combine(absDir, name), await rag.DownloadAsync(url, ct), ct);
            return "/" + Path.Combine(relDir, name).Replace('\\', '/') + $"?v={DateTime.UtcNow.Ticks}";
        }

        var stitchedUrl = await Copy(r.StitchedUrl, r.Stitched);
        var scenes = new List<RenderedScene>();
        foreach (var s in r.Scenes)
            scenes.Add(s with { PanelUrl = await Copy(s.PanelUrl, s.Panel) });

        log.LogInformation("Recap 렌더 완료: {Work} ~{Ep}화, 컷 {Count}개, backend={Backend}",
            r.WorkId, r.UpToEpisode, scenes.Count, r.Backend);
        return new RecapResult(text, stitchedUrl, scenes, r.Backend);
    }

    public async Task<RecapGif> RunGifAsync(GifRequest request, IProgress<string>? progress = null, CancellationToken ct = default,
        IProgress<JobProgress>? percent = null)
    {
        var job = await rag.StartGifAsync(request, ct);
        progress?.Report($"다시보기 GIF 작업 시작 ({job.Backend})");
        percent?.Report(new JobProgress(1, "시작"));

        var deadline = DateTime.UtcNow + TimeSpan.FromMinutes(_storage.RenderTimeoutMinutes);
        var shown = 0;
        while (job.Status is "queued" or "running")
        {
            if (DateTime.UtcNow > deadline)
                throw new TimeoutException($"GIF 생성이 {_storage.RenderTimeoutMinutes}분 안에 끝나지 않았습니다 (job {job.JobId}).");
            await Task.Delay(TimeSpan.FromSeconds(2), ct);
            job = await rag.GetGifJobAsync(job.JobId, ct);
            if (job.Progress is { } gp) percent?.Report(gp);
            var lines = job.Log ?? [];
            if (lines.Count > shown)
            {
                progress?.Report($"[{job.Backend}] {lines[^1]}");
                shown = lines.Count;
            }
        }
        if (job.Status != "done" || job.Result is null)
            throw new InvalidOperationException($"GIF 생성 실패: {job.Error}");

        var r = job.Result;
        var local = await StoreGifAsync(r, overwrite: true, ct);
        log.LogInformation("다시보기 GIF 완료: {Work} {From}~{To}화 backend={Backend} llm={Llm}",
            r.Storyboard.WorkId, r.Storyboard.FromEpisode, r.Storyboard.ToEpisode, r.Backend, r.Llm);
        return new RecapGif(r, local);
    }

    public async Task<IReadOnlyList<RecapGifEntry>> GetGifHistoryAsync(CancellationToken ct = default)
    {
        var items = await rag.GetGifHistoryAsync(ct);
        var list = new List<RecapGifEntry>();
        foreach (var it in items)
        {
            try { list.Add(new RecapGifEntry(it.WorkId, it.Title, it.CreatedAt, new RecapGif(it.Result, await StoreGifAsync(it.Result, overwrite: false, ct)))); }
            catch (Exception ex) { log.LogWarning(ex, "이전 GIF 불러오기 실패: {Gif}", it.Result.GifUrl); }
        }
        return list;
    }

    /// <summary>rag-service 의 GIF 를 웹 서버 wwwroot 로 복사하고 웹 주소를 돌려준다.</summary>
    private async Task<string> StoreGifAsync(GifResult r, bool overwrite, CancellationToken ct)
    {
        var sb = r.Storyboard;
        var relDir = Path.Combine(_storage.WebRelativeDir, Sanitize(sb.WorkId), "gif");
        var absDir = Path.Combine(env.WebRootPath, relDir);
        Directory.CreateDirectory(absDir);
        // 컷 수·길이가 다른 결과가 서로 덮어쓰지 않도록 rag-service 쪽 파일 이름을 그대로 쓴다
        var name = Sanitize(Path.GetFileNameWithoutExtension(r.GifUrl)) + $"_{Sanitize(r.Backend)}.gif";
        var abs = Path.Combine(absDir, name);
        if (overwrite || !File.Exists(abs))
            await File.WriteAllBytesAsync(abs, await rag.DownloadAsync(r.GifUrl, ct), ct);
        return "/" + Path.Combine(relDir, name).Replace('\\', '/') + $"?v={File.GetLastWriteTimeUtc(abs).Ticks}";
    }

    private static string Sanitize(string s)
        => string.Concat(s.Select(c => char.IsLetterOrDigit(c) || c == '-' || c == '_' ? c : '_'));
}
