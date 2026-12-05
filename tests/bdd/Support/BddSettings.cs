namespace Mecanica.Bdd;

internal enum GatewayProfile { Mechanic, Customer }

internal sealed record OrderSeed(Guid CustomerId, Guid VehicleId, Guid ServiceId, Guid MaterialId);

internal sealed class BddSettings(Uri gateway, OrderSeed seed, string mechanicToken, string customerToken)
{
    internal Uri Gateway { get; } = gateway;
    internal OrderSeed Seed { get; } = seed;

    internal string GetToken(GatewayProfile profile) => profile switch
    {
        GatewayProfile.Mechanic => mechanicToken,
        GatewayProfile.Customer => customerToken,
        _ => throw new ArgumentOutOfRangeException(nameof(profile))
    };

    internal static BddSettings FromEnvironment(Func<string, string?>? read = null)
    {
        read ??= Environment.GetEnvironmentVariable;

        string Required(string key) => read(key)?.Trim() is { Length: > 0 } value
            ? value
            : throw new InvalidOperationException($"Configure {key} para a suíte BDD.");

        Guid RequiredId(string key) => Guid.TryParse(Required(key), out var id) && id != Guid.Empty
            ? id
            : throw new InvalidOperationException($"Informe um UUID válido em {key}.");

        if (!Uri.TryCreate(Required("BDD_GATEWAY_URL"), UriKind.Absolute, out var url) ||
            url.Scheme is not ("https" or "http") || url.Query.Length > 0 ||
            url.Fragment.Length > 0 || url.UserInfo.Length > 0)
            throw new InvalidOperationException("Informe a URL base do Gateway em BDD_GATEWAY_URL, incluindo o estágio.");

        var seed = new OrderSeed(
            RequiredId("BDD_CUSTOMER_ID"), RequiredId("BDD_VEHICLE_ID"),
            RequiredId("BDD_SERVICE_ID"), RequiredId("BDD_MATERIAL_ID"));
        return new(new Uri(url.AbsoluteUri.TrimEnd('/') + "/"), seed,
            Required("BDD_MECHANIC_TOKEN"), Required("BDD_CUSTOMER_TOKEN"));
    }
}
