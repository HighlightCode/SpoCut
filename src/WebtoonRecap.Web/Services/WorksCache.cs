using WebtoonRecap.Core.Abstractions;
using WebtoonRecap.Core.Models;

namespace WebtoonRecap.Web.Services;

/// <summary>작품 목록을 접속(서킷) 단위로 잠깐 기억해 탭을 오갈 때마다 rag-service 를 다시 부르지 않게 한다.</summary>
public sealed class WorksCache(IRagClient rag)
{
    private IReadOnlyList<WorkInfo>? _works;
    private DateTime _at;
    private Task<IReadOnlyList<WorkInfo>>? _inflight;

    public Task<IReadOnlyList<WorkInfo>> GetAsync()
    {
        if (_works is not null && DateTime.UtcNow - _at < TimeSpan.FromSeconds(30)) return Task.FromResult(_works);
        return _inflight ??= LoadAsync();
    }

    private async Task<IReadOnlyList<WorkInfo>> LoadAsync()
    {
        try { _works = await rag.GetWorksAsync(); _at = DateTime.UtcNow; return _works; }
        finally { _inflight = null; }
    }
}
