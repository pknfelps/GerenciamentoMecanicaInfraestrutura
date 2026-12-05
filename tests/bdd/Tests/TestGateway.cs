using System.Net;
using System.Net.Http.Json;

namespace Mecanica.Bdd;

internal sealed class TestGateway(Func<HttpRequestMessage, CancellationToken, Task<HttpResponseMessage>> respond)
    : HttpMessageHandler
{
    internal static Dictionary<string, string> EnvironmentValues() => new()
    {
        ["BDD_GATEWAY_URL"] = "https://gateway.test/hom",
        ["BDD_MECHANIC_TOKEN"] = "local-mechanic",
        ["BDD_CUSTOMER_TOKEN"] = "local-customer",
        ["BDD_CUSTOMER_ID"] = Guid.NewGuid().ToString("D"),
        ["BDD_VEHICLE_ID"] = Guid.NewGuid().ToString("D"),
        ["BDD_SERVICE_ID"] = Guid.NewGuid().ToString("D"),
        ["BDD_MATERIAL_ID"] = Guid.NewGuid().ToString("D")
    };

    internal static BddSettings Settings()
    {
        var values = EnvironmentValues();
        return BddSettings.FromEnvironment(key => values.GetValueOrDefault(key));
    }

    internal static HttpResponseMessage Json(HttpStatusCode status, object body) =>
        new(status) { Content = JsonContent.Create(body) };

    protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken cancellationToken) =>
        respond(request, cancellationToken);
}
