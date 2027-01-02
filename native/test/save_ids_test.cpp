// save_ids.hpp alone: pairs of ids read from the game's own components
// (2026-12-19), and what must not be taken for one.
#include <cstdio>

#include "../src/save_ids.hpp"

using coopsync::persist::SaveIds;

namespace
{
    int failures = 0;
    void expect(bool ok, const char* what)
    {
        if (ok) return;
        ++failures;
        std::printf("FAIL %s\n", what);
    }
}

int main()
{
    SaveIds ids;
    ids.world(L"PersistentLevelVoyageWorld2/Game/Maps/VoyageWorld2");
    expect(!ids.ready(), "no component name yet");
    expect(!ids.same(9223372041480233829u, 9223372044860246179u, L"WeatherVolumeActor_C-584464221"), "without a component name nothing fits");
    ids.component(L"PersistentComponent");
    ids.component(L"VoyagePersistentActor");
    ids.component(L"PersistentActorComponent");
    expect(ids.ready(), "ready with names");
    expect(SaveIds::alone(1152921504606846976u), "a level's id stands alone");
    expect(!SaveIds::alone(9223372035538369076u), "the barge's lies among those made in play");
    expect(!SaveIds::alone(9223372041480233829u) && !SaveIds::alone(77), "made in play, and small ones");
    expect(ids.same(9223372041480233829u, 9223372044860246179u, L"WeatherVolumeActor_C-584464221"), "a thing");
    expect(ids.same(9223372041480233829u, 9223372044860246179u, L"WEATHERVOLUMEACTOR_c-584464221"), "in any case of letters");
    expect(ids.same(9223372050713941219u, 9223372052843943398u, L"BP_MountedCable_Electric_Thin_C-1190701594"), "a mounted cable");
    expect(ids.same(9223372050250842773u, 9223372052843943366u, L"BP_Cable_Extender_Socket_Electric_C-1190701626"), "a module");
    expect(ids.same(9223372050087691969u, 9223372052843943367u, L"BP_Cable_Extender_Socket_Electric_C-1190701626BP_Module_Generic_Switch_CButton"), "a part of it");
    expect(ids.same(9223372042313452923u, 9223372044860222027u, L"BP_Forklift_Possesable_C-584488375BP_ForkLiftLight_CLightActor"), "a light on a forklift");
    expect(!ids.same(9223372050713941219u, 9223372052843943398u, L"BP_MountedCable_Electric_Thin_C-1190701595"), "another name");
    expect(!ids.same(9223372050713941220u, 9223372052843943398u, L"BP_MountedCable_Electric_Thin_C-1190701594"), "another unique id");
    expect(!ids.same(9223372050713941219u, 9223372052843943399u, L"BP_MountedCable_Electric_Thin_C-1190701594"), "another runtime id");
    expect(!ids.same(9223372052843943398u, 9223372050713941219u, L"BP_MountedCable_Electric_Thin_C-1190701594"), "the wrong way round");
    expect(!ids.same(5u, 6u, L""), "no name");
    expect(!ids.same(5u, 6u, L"-"), "nothing but a dash");
    if (failures == 0) std::printf("ok\n");
    return failures;
}
