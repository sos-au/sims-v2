"""Synthetic legacy Django/SQLite source used by migration contract tests."""

from __future__ import annotations

import hashlib
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator


LEGACY_SOURCE_TABLES = (
    "configmgmt_sotsuser", "configmgmt_sotsgroup", "configmgmt_sotsuser_groups",
    "configmgmt_sotsuser_user_permissions", "auth_group", "auth_group_permissions",
    "auth_permission", "django_content_type", "configmgmt_centre", "configmgmt_address",
    "configmgmt_codes", "sangat_person", "sangat_family", "sangat_family_member",
    "sevamgmt_sevadar", "sevamgmt_sevadar_languages", "sevamgmt_certificate",
    "sevamgmt_sevadar_certificate", "sevamgmt_sevadardoc", "sevamgmt_sevadar_document",
    "sevamgmt_event", "sevamgmt_seva_area_detail", "sevamgmt_seva", "sevamgmt_waitlist",
    "sevamgmt_sevadar_idcard", "attandancemgmt_attendance", "attandancemgmt_sangat_attendance",
    "sevamgmt_sevadar_availability", "sevamgmt_skill", "sevamgmt_sevadar_skills",
    "configmgmt_dataimport", "django_admin_log", "django_migrations", "django_session",
)


@dataclass(frozen=True, slots=True)
class MediaFixture:
    relative_path: str
    sha256: str
    size: int


@dataclass(frozen=True, slots=True)
class LegacyDatabaseFixture:
    database_path: Path
    media_root: Path
    media_manifest: tuple[MediaFixture, ...]

    @property
    def db_path(self) -> Path:
        return self.database_path

    @property
    def source_tables(self) -> tuple[str, ...]:
        return LEGACY_SOURCE_TABLES

    @property
    def media_manifest_digest(self) -> str:
        payload = "".join(f"{item.relative_path}\0{item.sha256}\0{item.size}\n" for item in sorted(self.media_manifest, key=lambda item: item.relative_path))
        return hashlib.sha256(payload.encode()).hexdigest()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        """Open and always close the fixture read-only."""
        connection = sqlite3.connect(f"file:{self.database_path}?mode=ro", uri=True)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA query_only = ON")
        try:
            yield connection
        finally:
            connection.close()


def _create_schema(connection: sqlite3.Connection) -> None:
    schema_path = Path(__file__).resolve().parents[5] / "sims-docs" / "critical-analysis" / "simsv1" / "schema.sql"
    connection.executescript(schema_path.read_text(encoding="utf-8").replace("CREATE TABLE sqlite_sequence(name,seq);", ""))


def _insert_rows(connection: sqlite3.Connection) -> None:
    stamp = "2024-01-01T00:00:00"
    code_rows = [
        ("system", stamp, "system", stamp, "Country", "AUS", 1, "2024-01-01", "A", "Australia", "Australia"),
        ("system", stamp, "system", stamp, "State", "VIC", 2, "2024-01-01", "A", "Victoria", "Victoria"),
        ("system", stamp, "system", stamp, "Gender", "F", 3, "2024-01-01", "A", "Female", "Female"),
        ("system", stamp, "system", stamp, "Title", "MS", 4, "2024-01-01", "A", "Ms", "Ms"),
        ("system", stamp, "system", stamp, "Status", "ACTV", 5, "2024-01-01", "A", "Active", "Active"),
        ("system", stamp, "system", stamp, "Status", "RETIRED", 6, "2024-01-01", "A", "Retired", "Retired"),
        ("system", stamp, "system", stamp, "Event Type", "REGS", 7, "2024-01-01", "A", "Regular Seva", "Regular Seva"),
        ("system", stamp, "system", stamp, "Event Type", "UNKNOWN_EVENT", 8, "2024-01-01", "A", "Unknown event", "Unknown event"),
        ("system", stamp, "system", stamp, "Category", "SYN", 9, "2024-01-01", "A", "Synthetic category", "Synthetic category"),
        ("system", stamp, "system", stamp, "Seva Area", "KITCHEN", 10, "2024-01-01", "A", "Kitchen", "Kitchen"),
        ("system", stamp, "system", stamp, "Role", "SEVADAR", 11, "2024-01-01", "A", "Sevadar", "Sevadar"),
        ("system", stamp, "system", stamp, "Transport", "CAR", 12, "2024-01-01", "A", "Car", "Car"),
        ("system", stamp, "system", stamp, "Language", "HIN", 13, "2024-01-01", "A", "Hindi", "Hindi"),
        ("system", stamp, "system", stamp, "Language", "UNKNOWN_LANGUAGE", 14, "2024-01-01", "A", "Unknown language", "Unknown language"),
        ("system", stamp, "system", stamp, "Gender", "UNKNOWN_CODE", 15, "2024-01-01", "A", "Unknown code", "Unknown code"),
        ("system", stamp, "system", stamp, "Waitlist", "WAITING", 16, "2024-01-01", "A", "Waiting", "Waiting"),
    ]
    connection.executemany("INSERT INTO configmgmt_codes VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", code_rows)
    connection.execute("INSERT INTO configmgmt_address(created_by,created_dttm,updated_by,updated_dttm,address_id,street_address,suburb,pin,country_id,state_id) VALUES (?,?,?,?,?,?,?,?,?,?)", ("system",stamp,"system",stamp,1,"10 Synthetic Road","Fictionville","3000","AUS","VIC"))
    connection.executemany("INSERT INTO configmgmt_centre(created_by,created_dttm,updated_by,updated_dttm,centre_id,centre_name,notes,centre_address_id,type_id) VALUES (?,?,?,?,?,?,?,?,?)", [("system",stamp,"system",stamp,10,"Example Centre","Synthetic source row",1,"REGS"),("system",stamp,"system",stamp,11,"Example Centre","Duplicate-looking centre name",1,"UNKNOWN_EVENT")])
    connection.execute("INSERT INTO auth_group(id,name) VALUES (?,?)", (1,"Synthetic group"))
    connection.execute("INSERT INTO django_content_type(id,app_label,model) VALUES (?,?,?)", (1,"sots","user"))
    connection.execute("INSERT INTO auth_permission(id,content_type_id,codename,name) VALUES (?,?,?,?)", (1,1,"view_user","Can view user"))
    connection.execute("INSERT INTO configmgmt_sotsgroup(group_ptr_id) VALUES (?)", (1,))
    connection.execute("INSERT INTO configmgmt_sotsuser(id,password,last_login,is_superuser,username,first_name,last_name,email,is_staff,is_active,date_joined,designation,centre_id,must_change_password) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (1,"!disabled",None,0,"synthetic_operator","Synthetic","Operator","synthetic@example.invalid",1,1,stamp,None,10,0))
    connection.execute("INSERT INTO configmgmt_sotsuser_groups(id,sotsuser_id,group_id) VALUES (?,?,?)", (1,1,1))
    connection.execute("INSERT INTO configmgmt_sotsuser_user_permissions(id,sotsuser_id,permission_id) VALUES (?,?,?)", (1,1,1))
    people = [(100,"Alex","Example","Lex","0400000001","F","MS","Synthetic repeated-phone case A","ACTV"),(101,"Alexa","Example-Senior",None,"0400000001","F","MS","Synthetic repeated-phone case B","ACTV"),(102,"Casey","Example",None,"0300000002","UNKNOWN_CODE","MS","Synthetic retired row","RETIRED")]
    for person_id, first, last, nick, mobile, gender, title, comments, status in people:
        connection.execute("INSERT INTO sangat_person(created_by,created_dttm,updated_by,updated_dttm,id,first_name,middle_name,last_name,nick_name,mobile,home_phone,address_id,centre_id,gender_id,title_id,comments,status_id,phonetree_form,contact_preference) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", ("system",stamp,"system",stamp,person_id,first,None,last,nick,mobile,None,1,10 if person_id != 102 else 11,gender,title,comments,status,None,None))
    connection.execute("INSERT INTO sangat_family(created_by,created_dttm,updated_by,updated_dttm,family_id,family_phonetree_form,comments,address_id) VALUES (?,?,?,?,?,?,?,?)", ("system",stamp,"system",stamp,"200",None,"Synthetic family relationship",1))
    connection.executemany("INSERT INTO sangat_family_member(created_by,created_dttm,updated_by,updated_dttm,id,family_id,sangat_member_id) VALUES (?,?,?,?,?,?,?)", [("system",stamp,"system",stamp,201,"200",100),("system",stamp,"system",stamp,202,"200",101)])
    connection.execute("INSERT INTO sevamgmt_certificate(created_by,created_dttm,updated_by,updated_dttm,id,name,requires_id,requires_exp_dt,add_to_seva_report) VALUES (?,?,?,?,?,?,?,?,?)", ("system",stamp,"system",stamp,300,"Synthetic induction",0,1,1))
    sevadar_rows = [(600,100,"photos/600.bin",1980,"alex@example.invalid",1,"ACTV","synthetic-card-600",1),(601,101,"photos/missing.bin",1981,"alex2@example.invalid",0,"ACTV","synthetic-card-601",0),(602,102,None,2000,None,0,"RETIRED","synthetic-card-602",0)]
    for sid,pid,image,birth,email,initiated,status,qr,induction in sevadar_rows:
        connection.execute("INSERT INTO sevamgmt_sevadar(created_by,created_dttm,updated_by,updated_dttm,id,image,birth_year,email,emergency_contact_name,emergency_contact_phone,initiated,year_initiated,current_occupation,previous_occupation,other_languages,other_skill,general_comments,verified,last_verify_date,contact_relationship_id,person_id,status_id,induction_completed,waitlisted_for_satsang_seva,qr_code,parent_1_name,parent_1_number,parent_2_name,parent_2_number,relevant_experience) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", ("system",stamp,"system",stamp,sid,image,birth,email,"Synthetic Contact" if sid == 601 else None,"0400000001" if sid == 601 else None,initiated,None,"Synthetic occupation" if sid == 600 else None,None,"Hindi, UnknownLanguage" if sid == 600 else None,None,"Synthetic comments",1,None,None,pid,status,induction,0,qr,None,None,None,None,2 if sid == 600 else None))
    connection.executemany("INSERT INTO sevamgmt_sevadar_languages(id,sevadar_id,codes_id) VALUES (?,?,?)", [(1100,600,"HIN"),(1101,600,"UNKNOWN_LANGUAGE")])
    connection.execute("INSERT INTO sevamgmt_sevadar_certificate(created_by,created_dttm,updated_by,updated_dttm,id,cert_id,expiry_date,cert_name_id,sevadar_id,document) VALUES (?,?,?,?,?,?,?,?,?,?)", ("system",stamp,"system",stamp,800,"SYN-300","2025-01-01",300,600,None))
    connection.execute("INSERT INTO sevamgmt_sevadardoc(created_by,created_dttm,updated_by,updated_dttm,id,doc_name) VALUES (?,?,?,?,?,?)", ("system",stamp,"system",stamp,900,"Synthetic proof"))
    connection.execute("INSERT INTO sevamgmt_sevadar_document(created_by,created_dttm,updated_by,updated_dttm,id,doc_date,sevadar_id,sevadardoc_name_id,document_path) VALUES (?,?,?,?,?,?,?,?,?)", ("system",stamp,"system",stamp,901,"2024-01-01",600,900,"docs/901.pdf"))
    connection.executemany("INSERT INTO sevamgmt_event(created_by,created_dttm,updated_by,updated_dttm,id,name,start_date,end_date,centre_id,type_id) VALUES (?,?,?,?,?,?,?,?,?,?)", [("system",stamp,"system",stamp,400,"Synthetic regular seva","2024-04-06","2024-04-07",10,"REGS"),("system",stamp,"system",stamp,401,"Synthetic unknown event","2024-04-07","2024-04-07",11,"UNKNOWN_EVENT")])
    connection.execute("INSERT INTO sevamgmt_seva_area_detail(created_by,created_dttm,updated_by,updated_dttm,id,seva_sub_area,category_id,event_type_id,seva_area_id,status_id) VALUES (?,?,?,?,?,?,?,?,?,?)", ("system",stamp,"system",stamp,500,"Synthetic kitchen","SYN","REGS","KITCHEN","ACTV"))
    connection.executemany("INSERT INTO sevamgmt_seva(created_by,created_dttm,updated_by,updated_dttm,id,start_date,end_date,assigned_team_id,centre_id,event_id,role_id,sevadar_id,status_id,comments) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", [("system",stamp,"system",stamp,1200,"2024-04-06","2024-04-07",500,10,400,"SEVADAR",600,"ACTV","Synthetic assignment"),("system",stamp,"system",stamp,1201,"2024-04-07","2024-04-07",500,11,401,"SEVADAR",601,"ACTV","Synthetic assignment")])
    connection.execute("INSERT INTO sevamgmt_waitlist(created_by,created_dttm,updated_by,updated_dttm,id,can_reach_on_time,family_dependent,family_arrangement,caller_comments,caller_attempts,original_waitlist_on,revised_waitlist_on,available,revised_waitlist_by_id,sevadar_id,status_id,transport_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", ("system",stamp,"system",stamp,1250,1,0,"Synthetic arrangement","Synthetic call",1,"2024-01-01","2024-01-02",1,None,601,"WAITING","CAR"))
    connection.executemany("INSERT INTO sevamgmt_sevadar_idcard(updated_by,created_by,id,distribution_status,card_number,issue_date,expiry_date,handed_to,handover_details,comments,created_dttm,updated_dttm,sevadar_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", [("system","system",1000,0,"CARD-600-OLD","2023-01-01","2023-12-31","staff","Synthetic handover","Synthetic old card",stamp,stamp,600),("system","system",1001,1,"CARD-600-CURRENT","2024-01-01",None,"staff","Synthetic handover","Synthetic current card",stamp,stamp,600)])
    connection.execute("INSERT INTO attandancemgmt_attendance(id,created_by,updated_by,scheduled_time,start_time,end_time,created_dttm,updated_dttm,seva_id) VALUES (?,?,?,?,?,?,?,?,?)", (1300,"system","system","2024-04-07T02:30:00","2024-04-07T02:30:00","2024-04-07T03:15:00",stamp,stamp,1200))
    connection.execute("INSERT INTO attandancemgmt_sangat_attendance(id,created_by,created_dttm,updated_by,updated_dttm,event_date,cars,adults_main_hall,adults_family_area,children_family_area,children_lwr_story_time,children_life_talk,event_id,sangat_in_buses,comments) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (1400,"system",stamp,"system",stamp,"2024-04-07",2,12,3,1,2,1,400,4,"Synthetic attendance"))
    connection.execute("INSERT INTO sevamgmt_sevadar_availability(created_by,created_dttm,updated_by,updated_dttm,id,centre_id,seva_type_id,sevadar_id,weekday_id) VALUES (?,?,?,?,?,?,?,?,?)", ("system",stamp,"system",stamp,700,11,"REGS",602,"REGS"))
    connection.execute("INSERT INTO sevamgmt_skill(created_by,created_dttm,updated_by,updated_dttm,id,name,demand,status,type_id) VALUES (?,?,?,?,?,?,?,?,?)", ("system",stamp,"system",stamp,"SKILL1","Synthetic skill","0",1,"REGS"))
    connection.execute("INSERT INTO sevamgmt_sevadar_skills(id,sevadar_id,skill_id) VALUES (?,?,?)", (1501,600,"SKILL1"))
    connection.execute("INSERT INTO configmgmt_dataimport(id,created_by,created_dttm,updated_by,updated_dttm,input_file,import_date,total_rows,row_created,row_errors,import_type_id,error_log,info_log) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", (1600,"system",stamp,"system",stamp,"synthetic.csv","2024-01-01","3","3","0","REGS",None,None))
    connection.execute("INSERT INTO django_admin_log(id,action_time,object_id,object_repr,change_message,content_type_id,user_id,action_flag) VALUES (?,?,?,?,?,?,?,?)", (1700,stamp,"100","Synthetic person","Synthetic change",1,1,1))
    connection.execute("INSERT INTO django_migrations(id,app,name,applied) VALUES (?,?,?,?)", (1800,"sangat","0001_initial",stamp))
    connection.execute("INSERT INTO django_session(session_key,session_data,expire_date) VALUES (?,?,?)", ("synthetic-session","encoded-synthetic-session","2099-01-01T00:00:00"))


def build_legacy_database(tmp_path: Path) -> LegacyDatabaseFixture:
    """Build a disposable source database and generated synthetic media."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    database_path = tmp_path / "legacy_fixture.sqlite3"
    media_root = tmp_path / "legacy_media"
    media_root.mkdir()
    photo_path = media_root / "photos" / "600.bin"
    photo_path.parent.mkdir()
    photo_bytes = b"synthetic-fixture-media-v1"
    photo_path.write_bytes(photo_bytes)
    connection = sqlite3.connect(database_path)
    try:
        _create_schema(connection)
        _insert_rows(connection)
        connection.commit()
    finally:
        connection.close()
    return LegacyDatabaseFixture(database_path, media_root, (MediaFixture("photos/600.bin", hashlib.sha256(photo_bytes).hexdigest(), len(photo_bytes)),))
