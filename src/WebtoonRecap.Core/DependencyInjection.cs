using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Options;
using WebtoonRecap.Core.Abstractions;
using WebtoonRecap.Core.Options;
using WebtoonRecap.Core.Services;

namespace WebtoonRecap.Core;

public static class DependencyInjection
{
    public static IServiceCollection AddWebtoonRecap(this IServiceCollection services, IConfiguration config)
    {
        services.Configure<RagServiceOptions>(config.GetSection(RagServiceOptions.Section));
        services.Configure<RecapStorageOptions>(config.GetSection(RecapStorageOptions.Section));

        services.AddHttpClient<IRagClient, AutoRagClient>((sp, http) =>
        {
            var o = sp.GetRequiredService<IOptions<RagServiceOptions>>().Value;
            http.BaseAddress = new Uri(o.BaseUrl.TrimEnd('/') + "/");
            http.Timeout = TimeSpan.FromSeconds(o.TimeoutSeconds);
        });

        services.AddScoped<IRecapPipeline, RecapPipeline>();
        return services;
    }
}
