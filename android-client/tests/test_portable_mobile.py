import errno
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import portable_mobile as mobile

ASSET = os.environ.get("NPR_BUNDLED_ENGINE_ZIP")


@unittest.skipUnless(ASSET, "Set NPR_BUNDLED_ENGINE_ZIP to the verified original engine asset")
class PortableCampaignTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        identifier = json.loads(mobile.create(self.base, ASSET, "Берег", "Ада", "Пирс", "Северный маяк"))["id"]
        self.root = self.base / "worlds" / identifier

    def prepare(self, player=""):
        return json.loads(mobile.prepare(self.root, player))

    def inspect(self, packet, player, proposal):
        return json.loads(mobile.inspect(self.root, packet["cursor"], player, json.dumps(proposal)))

    def play(self, player, proposal):
        packet = self.prepare(player)
        result = self.inspect(packet, player, proposal)
        self.assertTrue(result["ok"], result)
        return json.loads(mobile.commit(self.root, packet["cursor"], player, result["ticket"]))

    def test_create_offline_roundtrip_and_supersession(self):
        self.assertTrue(json.loads(self.prepare()["user"])["opening_scene"])
        played = self.play("", {"draft":"На двери мелом выведено «закрыто».", "beat":"discovery", "memory":[
            {"key":"door.state", "subject":"beacon", "category":"canon", "status":"open", "visibility":"player_known",
             "text":"Табличка отмечает закрытый вход.", "evidence":"На двери мелом выведено «закрыто»."}]})
        note = json.loads(mobile.memory_view(self.root))["rows"][0]
        state = json.loads(mobile.revise_note(self.root, played["revision"], note["key"], note["source_event"],
                                               "Вход", "Надпись старая. Дверь открыта.", False))
        self.assertEqual(state["at"], played["at"])
        versions = json.loads(mobile.memory_view(self.root, note["key"]))["rows"]
        self.assertEqual([x["authority"] for x in versions], ["player","played"])
        self.assertEqual(versions[0]["previous"], note["source_event"])
        self.assertTrue(any(x["superseded"] for x in json.loads(mobile.search(self.root,"табличка"))["hits"]))
        self.assertIn("Дверь открыта", self.prepare("осматриваю вход")["user"])
        zipped = self.base / "saved.zip"
        mobile.export_state(self.root, zipped)
        imported = json.loads(mobile.import_state(self.base / "fresh", ASSET, zipped))["id"]
        restored = self.base / "fresh" / "worlds" / imported
        self.assertEqual(json.loads(mobile.memory_view(restored, note["key"]))["rows"], versions)
        self.assertEqual(json.loads(mobile.history(restored)), json.loads(mobile.history(self.root)))

    def test_create_and_checkpoint_with_android_hard_link_policy(self):
        with mock.patch("os.link", side_effect=PermissionError(errno.EACCES, "hard links are disabled")):
            identifier = json.loads(mobile.create(self.base, ASSET, "Порт", "Мира", "Берег", ""))["id"]
            root = self.base / "worlds" / identifier
            snapshot = self.base / "copy.sqlite"
            current = mobile.game(root)
            self.assertTrue(current.checkpoint(snapshot)["ok"])
            saved = snapshot.read_bytes()
            with self.assertRaises(FileExistsError):
                current.checkpoint(snapshot)
            self.assertEqual(snapshot.read_bytes(), saved)

    def test_invalid_scene_quote_does_not_block_acceptance(self):
        prose = "В тумане звенит медный колокол."
        good = {"key":"bell","subject":"beacon","category":"canon","status":"open","visibility":"player_known",
                "text":"У маяка слышен колокол.","evidence":prose}
        bad = dict(good, key="beacon", text="Маяк обитаем.", evidence="В маяке горит свет.")
        packet = self.prepare()
        reviewed = self.inspect(packet, "", {"draft":prose, "memory":[good, bad]})
        self.assertTrue(reviewed["ok"], reviewed)
        self.assertEqual(reviewed["unconfirmed_notes"], 1)
        result = json.loads(mobile.commit(self.root, packet["cursor"], "", reviewed["ticket"]))
        self.assertEqual(result["last_reply"], prose)
        self.assertEqual([row["key"] for row in json.loads(mobile.memory_view(self.root))["rows"]], ["bell"])

    def test_compact_scene_retry_keeps_confirmed_guidance_and_respects_rolls(self):
        state = self.play("", {"draft":"На пирсе звенит колокол."})
        mobile.revise_note(self.root,state["revision"],"","","Подача","В начале укажи погоду.",True)
        action = "Пытаюсь открыть заклинивший люк"
        packet = json.loads(mobile.prepare(self.root,action,True))
        self.assertIn("В начале укажи погоду.",packet["user"])
        self.assertIn("На пирсе звенит колокол.",packet["user"])
        self.assertTrue(packet["scene_retry"])
        request = json.dumps({"requests":[{"op":"roll","id":"attempt","purpose":"проверка люка"}]})
        mobile.resolve_requests(self.root,packet["cursor"],request)
        updated = json.loads(mobile.prepare(self.root,action,True))
        self.assertIn("rolls_for_this_action",updated["user"])
        self.assertFalse(updated["scene_retry"])

    def test_edit_preferences_and_out_of_game_source(self):
        start = "Ведущему: давай меньше мелодрамы и больше сухого юмора."
        state = self.play(start, {"draft":"Принято.","memory":[{"key":"style","category":"canon","subject":"guidance",
            "status":"open","visibility":"player_known","text":"Меньше мелодрамы, уместен сухой юмор.","authority":"player",
            "evidence":"давай меньше мелодрамы и больше сухого юмора"}]})
        self.assertEqual(state["at"],mobile.START)
        self.assertEqual(state["local_turns"],0)
        self.assertEqual(state["last_player"],start)
        ref = "event:"+mobile.cursor_for(0,start).split(":",1)[1]
        self.assertIn(start,json.loads(mobile.source_view(self.root,ref))["hits"][0]["text"])
        self.assertIn(ref, [hit["ref"] for hit in json.loads(mobile.search(self.root, "давай"))["hits"]])
        self.assertIn(start, json.loads(mobile.history(self.root))["hits"][0]["text"])
        guide = json.loads(self.prepare()["user"])["player_guidance"][0]
        changed = json.loads(mobile.revise_note(self.root,state["revision"],guide["key"],guide["source_event"],
                                                  "Темп", "Делай паузы перед важным выбором.", True))
        self.assertEqual(changed["at"],state["at"])
        revised = json.loads(self.prepare()["user"])["player_guidance"][0]
        self.assertIn("паузы",revised["text"])
        self.assertNotIn("юмор",revised["text"])

    def test_durable_draft_and_roll_replay(self):
        action = "Пытаюсь открыть заклинивший люк"
        packet = self.prepare(action)
        request = json.dumps({"requests":[{"op":"roll","id":"attempt","purpose":"проверка люка"}]})
        roll = json.loads(mobile.resolve_requests(self.root,packet["cursor"],request))["responses"][0]["value"]
        scene = {"draft":"Люк скрипит, когда ты пробуешь его открыть."}
        receipt = self.inspect(packet,action,scene)
        self.assertTrue(receipt["ok"],receipt)
        self.assertEqual(json.loads(mobile.status(self.root))["pending_draft"]["scene"],scene["draft"])
        mobile.discard(self.root,packet["cursor"])
        replay = json.loads(mobile.resolve_requests(self.root,packet["cursor"],request))["responses"][0]["value"]
        self.assertEqual(roll,replay)
        receipt = self.inspect(packet,action,scene)
        one = mobile.commit(self.root,packet["cursor"],action,receipt["ticket"])
        two = mobile.commit(self.root,packet["cursor"],action,receipt["ticket"])
        self.assertEqual(json.loads(one)["local_turns"],1)
        self.assertEqual(one,two)

    def test_correct_played_world_fact(self):
        state = self.play("", {"draft": "Ворота заперты.", "events": [{
            "seconds": 0, "visibility": "player_known", "summary": "Ворота заперты.",
            "operations": [{"op": "set_fact", "subject": "beacon", "name": "gate",
                            "value": "locked", "visibility": "player_known"}],
        }]})
        fact = json.loads(mobile.facts_view(self.root))["rows"][0]
        changed = json.loads(mobile.revise_fact(self.root, state["revision"], "beacon", "gate",
                                                fact["source_event"], "открыты"))
        self.assertEqual(mobile.game(self.root).world(subject="beacon")["facts"][0]["value"], "открыты")
        self.assertEqual(json.loads(mobile.status(self.root))["at"], state["at"])
        versions = json.loads(mobile.facts_view(self.root, "beacon", "gate"))["rows"]
        self.assertEqual([json.loads(row["text"]) for row in versions], ["открыты", "locked"])
        self.assertEqual(versions[1]["source_event"], fact["source_event"])
        mobile.revise_fact(self.root, changed["revision"], "beacon", "gate", versions[0]["source_event"], "", True)
        self.assertFalse(json.loads(mobile.facts_view(self.root))["rows"])
        self.assertEqual(json.loads(mobile.facts_view(self.root, "beacon", "gate"))["rows"][0]["status"], "retracted")

    def test_original_world_queue_and_private_memory(self):
        self.play("", {"draft":"К пирсу выходит смотритель.","present":["guard"],"events":[
            {"seconds":0,"visibility":"gm_only","summary":"Смотритель собирается проверить свет.","operations":[
             {"op":"upsert_npc","npc":{"id":"guard","name":"Смотритель","profile":{"goal":"Проверить свет"}}},
             {"op":"start_process","id":"watch","owner":"guard","goal":"Проверить свет","due_at":"0001-01-01T09:00:00",
              "visibility":"gm_only","notes":"Смена в девять"},
             {"op":"configure_process","id":"watch","plan":{"premise":"Утренний обход","options":[
                 {"id":"inspect","intent":"Проверить свет","status":"resolved","outcome":"Лампы не горят", "effects":[
                     {"op":"set_fact","subject":"beacon","name":"lights","value":"off","visibility":"gm_only"}]}]}}]}]})
        action = "Жду до десяти"
        packet = self.prepare(action)
        self.assertFalse(self.inspect(packet,action,{"draft":"Часы бьют десять.","seconds":7200})["ok"])
        result = mobile.resolve_requests(self.root,packet["cursor"],json.dumps({"requests":[{"op":"world","seconds":7200}]}))
        process = json.loads(result)["responses"][0]["value"]["due"][0]
        state=self.play(action,{"draft":"Часы бьют десять.","seconds":7200,"events":[
            {"seconds":3600,"visibility":"gm_only","summary":"Смотритель закончил обход.","operations":[
                 {"op":"take_process_step","process":"watch","option":"inspect","plan_source":process["plan_source"],
                  "reason":"Проверка по графику смены"}]}]})
        self.assertEqual(state["at"],"0001-01-01T10:00:00")
        self.assertEqual(mobile.game(self.root).world(audience="gm",subject="beacon")["facts"][0]["value"],"off")
        self.assertFalse(json.loads(mobile.search(self.root,"Утренний обход"))["hits"])
