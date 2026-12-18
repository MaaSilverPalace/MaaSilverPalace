using System.Text.Json;
using System.Text.Json.Serialization;

namespace MSA;

public sealed record MissionGuide(string Tab, string Task, string Unit, string Place, string Steps,
    string Notice, string? Route)
{
    private static MissionGuide[] Load()
    {
        using var file = typeof(MissionGuide).Assembly.GetManifestResourceStream("MSA.warrant_guides.json");
        return JsonSerializer.Deserialize<MissionGuide[]>(file!) ?? [];
    }
    private static readonly MissionGuide[] Guides = Load();

    public static MissionGuide? Find(WarrantMission row)
    {
        if (row.Progress.Split('/') is not [_, var total]) return null;
        // Require an exact task and target. A wrong OCR digit must not select a similar guide.
        string name = row.Name.Replace(" ", "").Replace("：", ":");
        var hits = Guides.Where(g => g.Tab == row.Tab &&
            g.Task.Replace("{n}", total) == name && (g.Task.Contains("{n}") || total == "1")).ToArray();
        return hits.Length == 1 ? hits[0] : null;
    }
}

public sealed partial record WarrantMission
{
    [JsonIgnore] public MissionGuide? Guide => MissionGuide.Find(this);
}
